#!/usr/bin/env python3
"""Verify declarative local LLM backends, packages/services/providers gating, and sync scripts."""

import ast
import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path

from _testlib import capture, context_overlay, render

root = Path(sys.argv[1]).resolve()
hf_template = (
    root / "home/.chezmoiscripts/run_onchange_after_970_sync-hf-models.py.tmpl"
).read_text()
ollama_template = (
    root / "home/.chezmoiscripts/run_onchange_after_971_sync-ollama-models.py.tmpl"
).read_text()
offline = {"CI": "false", "GITHUB_ACTIONS": "false"}


def host_patch(
    *,
    os_name="darwin",
    arch="arm64",
    host_env="personal",
    roles=("llm",),
    mem_gb=32,
    home_dir=None,
    local=None,
):
    patch = {
        "host_env": host_env,
        "device_type": "desktop",
        "roles": list(roles),
        "mem_gb": mem_gb,
        "disk_gb": 512,
        "chezmoi": {"os": os_name, "arch": arch},
    }
    if home_dir is not None:
        patch["chezmoi"]["homeDir"] = str(home_dir)
    if local is not None:
        patch["llm"] = {"local": local}
    return patch


def eval_template(expr, **host_kwargs):
    overlay = context_overlay(host_patch(**host_kwargs))
    return json.loads(render(root, overlay + expr, env={"CI": "true", "GITHUB_ACTIONS": "true"}))


# 1. Live llm/local.yaml: rapid-mlx and llama-cpp have declared models.
resolved_llm = eval_template('{{ includeTemplate "llm/local-resolve" $ctx }}')
assert resolved_llm["backends"]["rapid-mlx"]["enabled"] is True
assert resolved_llm["backends"]["rapid-mlx"]["serve"]["model"] == "LiquidAI/LFM3-1.7B-MLX-4bit"
assert resolved_llm["backends"]["rapid-mlx"]["serve"]["args"] == ["--idle-unload-seconds", "900"]
llama_cpp = resolved_llm["backends"]["llama-cpp"]
assert llama_cpp["enabled"] is True
assert llama_cpp["serve"]["model"] == "DictionLabs/Raccoon-0.6B:q5_k_m"
assert llama_cpp["serve"]["args"] == [
    "--host", "127.0.0.1", "--port", "8080", "-c", "4096",
    "--jinja", "--reasoning", "off", "--temp", "0",
]
assert {
    "backend": "llama-cpp",
    "id": "DictionLabs/Raccoon-0.6B:q5_k_m",
    "repo": "DictionLabs/Raccoon-0.6B",
    "include": ["*q5_k_m*.gguf"],
} in resolved_llm["hf_models"]
assert "handy-computer/*" in resolved_llm["hf_external"]
for inactive in ("mlx-lm", "mlx-vlm", "ollama"):
    assert resolved_llm["backends"][inactive]["enabled"] is False, inactive
    assert resolved_llm["backends"][inactive]["host_enabled"] is True, inactive

# On linux, handy is disabled so handy-computer/* is no longer protected.
resolved_linux = eval_template(
    '{{ includeTemplate "llm/local-resolve" $ctx }}', os_name="linux"
)
assert "handy-computer/*" not in resolved_linux["hf_external"]

# Non-llm host: every local backend is off (including host_enabled).
resolved_work = eval_template(
    '{{ includeTemplate "llm/local-resolve" $ctx }}', roles=("work",)
)
assert resolved_work["hf_host_enabled"] is False
assert resolved_work["ollama_host_enabled"] is False
for name, state in resolved_work["backends"].items():
    assert state["enabled"] is False, name

# Non-arm64 darwin host: MLX backends off, llama-cpp/ollama still host_enabled.
resolved_x64 = eval_template(
    '{{ includeTemplate "llm/local-resolve" $ctx }}', arch="amd64"
)
assert resolved_x64["backends"]["rapid-mlx"]["host_enabled"] is False
assert resolved_x64["backends"]["rapid-mlx"]["enabled"] is False
assert resolved_x64["backends"]["llama-cpp"]["host_enabled"] is True

# 2. Package gating: backends without enabled models must not be installed.
py_llm = eval_template(
    '{{ includeTemplate "package/items" (dict "ctx" $ctx "path" (list "python" "tools")) }}'
)
py_names = {item["name"] if isinstance(item, dict) else item for item in py_llm}
assert "rapid-mlx" in py_names
assert "mlx-lm" not in py_names
assert "mlx-vlm" not in py_names

brews_llm = eval_template(
    '{{ includeTemplate "package/items" (dict "ctx" $ctx "path" (list "darwin" "brews")) }}'
)
brew_names = {item["name"] if isinstance(item, dict) else item for item in brews_llm}
assert "ollama" not in brew_names
assert "llama.cpp" in brew_names

py_work = eval_template(
    '{{ includeTemplate "package/items" (dict "ctx" $ctx "path" (list "python" "tools")) }}',
    roles=("work",),
)
py_work_names = {item["name"] if isinstance(item, dict) else item for item in py_work}
assert "rapid-mlx" not in py_work_names

# Adding models enables those backends' packages, services, and providers.
custom_local = {
    "backends": {
        "rapid-mlx": {
            "when": {"enabled": {"os": ["darwin"], "arch": ["arm64"], "roles": ["llm"]}},
            "serve": {"model": ["org/big", "org/small"], "args": ["--port", "8000"]},
            "models": [
                {"id": "org/big", "when": {"enabled": {"mem_gb": {"min": 64}}}},
                "org/small",
            ],
        },
        "mlx-lm": {
            "when": {"enabled": {"os": ["darwin"], "arch": ["arm64"], "roles": ["llm"]}},
            "models": ["org/lm-model"],
        },
        "mlx-vlm": {
            "when": {"enabled": {"os": ["darwin"], "arch": ["arm64"], "roles": ["llm"]}},
            "models": [],
        },
        "ollama": {
            "when": {"enabled": {"roles": ["llm"]}},
            "models": ["qwen3:8b"],
        },
        "llama-cpp": {
            "when": {"enabled": {"roles": ["llm"]}},
            "serve": {"model": "org/gguf:Q4_K_M", "args": ["--port", "8080"]},
            "models": ["org/gguf:Q4_K_M"],
        },
    }
}
py_custom = eval_template(
    '{{ includeTemplate "package/items" (dict "ctx" $ctx "path" (list "python" "tools")) }}',
    local=custom_local,
)
py_custom_names = {item["name"] if isinstance(item, dict) else item for item in py_custom}
assert {"rapid-mlx", "mlx-lm"} <= py_custom_names
assert "mlx-vlm" not in py_custom_names

brews_custom = eval_template(
    '{{ includeTemplate "package/items" (dict "ctx" $ctx "path" (list "darwin" "brews")) }}',
    local=custom_local,
)
brew_custom_names = {item["name"] if isinstance(item, dict) else item for item in brews_custom}
assert {"ollama", "llama.cpp"} <= brew_custom_names

# 3. Service gating and serve candidate resolution.
svcs_32 = eval_template('{{ includeTemplate "service/services" $ctx }}', local=custom_local, mem_gb=32)
by_target_32 = {f'{s["tool"]}.{s.get("target", "")}': s for s in svcs_32}
assert by_target_32["uv.rapid-mlx"]["programArguments"][-3:] == ["org/small", "--port", "8000"]
assert by_target_32["llama-cpp.server"]["programArguments"][-3:] == ["org/gguf:Q4_K_M", "--port", "8080"]

svcs_64 = eval_template('{{ includeTemplate "service/services" $ctx }}', local=custom_local, mem_gb=64)
by_target_64 = {f'{s["tool"]}.{s.get("target", "")}': s for s in svcs_64}
assert by_target_64["uv.rapid-mlx"]["programArguments"][-3:] == ["org/big", "--port", "8000"]

# Default live config on non-llm host puts rapid-mlx and llama-cpp in disabled list.
svcs_disabled = eval_template(
    '{{ includeTemplate "service/services" (merge (dict "serviceSelect" "disabled") $ctx) }}',
    roles=("work",),
)
disabled_targets = {f'{s["tool"]}.{s.get("target", "")}' for s in svcs_disabled}
assert {"uv.rapid-mlx", "llama-cpp.server"} <= disabled_targets

# 4. Provider gating in llm/tool-config (gptel references mlx, llama, ollama).
gptel_live = eval_template('{{ includeTemplate "llm/tool-config" (merge (dict "tool" "gptel") $ctx) }}')
assert "mlx" in gptel_live["providers"]
assert "ollama" not in gptel_live["providers"]
assert "llama" in gptel_live["providers"]

gptel_custom = eval_template(
    '{{ includeTemplate "llm/tool-config" (merge (dict "tool" "gptel") $ctx) }}',
    local=custom_local,
)
assert {"mlx", "ollama", "llama"} <= set(gptel_custom["providers"])

# 5. Sync scripts: rendering gates and offline execution tests.
def render_script(template, *, env=None, **host_kwargs):
    prefix = (
        '{{- $_ := set . "host_env" ' + json.dumps(host_kwargs.get("host_env", "personal")) + " -}}"
        '{{- $_ := set . "roles" (fromJson ' + json.dumps(json.dumps(list(host_kwargs.get("roles", ("llm",))))) + ") -}}"
        '{{- $_ := set . "mem_gb" ' + str(host_kwargs.get("mem_gb", 32)) + " -}}"
        '{{- $_ := set .chezmoi "os" ' + json.dumps(host_kwargs.get("os_name", "darwin")) + " -}}"
        '{{- $_ := set .chezmoi "arch" ' + json.dumps(host_kwargs.get("arch", "arm64")) + " -}}"
    )
    if "local" in host_kwargs and host_kwargs["local"] is not None:
        prefix += (
            '{{- $_ := set .llm "local" (fromJson '
            + json.dumps(json.dumps(host_kwargs["local"]))
            + ") -}}"
        )
    return render(root, template, prefix=prefix, env={**offline, **(env or {})})


assert not render_script(hf_template, roles=("work",)).strip()
assert not render_script(hf_template, host_env="ci").strip()
assert not render_script(hf_template, env={"CI": "true"}).strip()
assert not render_script(ollama_template, roles=("work",)).strip()
assert not render_script(ollama_template, host_env="ci").strip()

with tempfile.TemporaryDirectory() as tmp:
    home = Path(tmp)
    bins = home / ".local/bin"
    bins.mkdir(parents=True)
    hf_cache = home / ".cache/huggingface/hub"
    hf_cache.mkdir(parents=True)
    log = home / "calls.log"

    # Mock hf CLI
    hf_mock = bins / "hf"
    hf_mock.write_text(
        "#!/bin/sh\n"
        'if [ "$1" = cache ] && [ "$2" = ls ]; then\n'
        '  [ "${MOCK_HF_LS_FAIL:-0}" = 0 ] || { echo "ls failed" >&2; exit 2; }\n'
        '  printf "%s\\n" "$MOCK_HF_INSTALLED"\n'
        "  exit 0\n"
        "fi\n"
        'printf "hf %s\\n" "$*" >> "$MOCK_LOG"\n'
        'if [ "$1" = download ] && [ "${MOCK_HF_DL_FAIL:-0}" != 0 ]; then exit 3; fi\n'
        'if [ "$1" = cache ] && [ "$2" = rm ] && [ "${MOCK_HF_RM_FAIL:-0}" != 0 ]; then exit 4; fi\n'
    )
    hf_mock.chmod(0o755)

    # Mock rapid-mlx CLI
    rapid_mock = bins / "rapid-mlx"
    rapid_mock.write_text(
        "#!/bin/sh\n"
        'printf "rapid-mlx %s\\n" "$*" >> "$MOCK_LOG"\n'
        '[ "${MOCK_RAPID_FAIL:-0}" = 0 ] || exit 5\n'
    )
    rapid_mock.chmod(0o755)

    # Mock ollama CLI
    ollama_mock = bins / "ollama"
    ollama_mock.write_text(
        "#!/bin/sh\n"
        'if [ "$1" = list ]; then\n'
        '  [ "${MOCK_OLLAMA_LS_FAIL:-0}" = 0 ] || { echo "daemon down" >&2; exit 2; }\n'
        '  printf "%s\\n" "$MOCK_OLLAMA_INSTALLED"\n'
        "  exit 0\n"
        "fi\n"
        'printf "ollama %s\\n" "$*" >> "$MOCK_LOG"\n'
        'if [ "$1" = pull ] && [ "${MOCK_OLLAMA_PULL_FAIL:-0}" != 0 ]; then exit 3; fi\n'
    )
    ollama_mock.chmod(0o755)

    hf_script = home / "sync-hf.py"
    hf_script.write_text(render_script(hf_template, local=custom_local))
    ast.parse(hf_script.read_text())

    base_env = {
        "HOME": str(home),
        "PATH": "/usr/bin:/bin",
        "HF_HUB_CACHE": str(hf_cache),
        "MOCK_LOG": str(log),
    }

    def run_py(script_path, extra):
        return subprocess.run(
            [sys.executable, str(script_path)],
            env={**base_env, **extra},
            text=True,
            capture_output=True,
            check=False,
        )

    # HF: pull missing models, skip cached whole-repo model, keep hf_external, prune undeclared.
    custom_local_with_ext = {
        **custom_local,
        "hf_external": [{"repo": "handy-computer/*", "owner": "handy"}],
    }
    hf_script.write_text(render_script(hf_template, local=custom_local_with_ext))
    ast.parse(hf_script.read_text())

    installed_json = json.dumps([
        {"id": "model/org/lm-model", "repo_id": "org/lm-model", "repo_type": "model"},
        {"id": "model/org/stale-model", "repo_id": "org/stale-model", "repo_type": "model"},
        {"id": "model/handy-computer/cohere-transcribe-2.0-gguf", "repo_id": "handy-computer/cohere-transcribe-2.0-gguf", "repo_type": "model"},
        {"id": "dataset/org/keep-dataset", "repo_id": "org/keep-dataset", "repo_type": "dataset"},
    ])
    res = run_py(hf_script, {"MOCK_HF_INSTALLED": installed_json})
    assert res.returncode == 0, res.stderr
    lines = log.read_text().splitlines()
    assert lines == [
        "hf download org/gguf --include *Q4_K_M*.gguf",
        "rapid-mlx pull org/small",
        "hf cache rm model/org/stale-model --yes",
    ], lines

    # HF: failed pull must NOT prune stale model.
    log.unlink()
    res = run_py(hf_script, {"MOCK_HF_INSTALLED": installed_json, "MOCK_RAPID_FAIL": "1"})
    assert res.returncode == 1
    lines = log.read_text().splitlines()
    assert not any("cache rm" in line for line in lines), lines

    # HF: failed cache listing must NOT prune stale model.
    log.unlink()
    res = run_py(hf_script, {"MOCK_HF_LS_FAIL": "1"})
    assert res.returncode == 1
    assert not any("cache rm" in line for line in log.read_text().splitlines())

    # HF: empty declared models on llm host still prunes all cached HF models (including unowned handy).
    empty_local = {
        "backends": {
            "rapid-mlx": {"when": {"enabled": {"roles": ["llm"]}}, "models": []},
            "mlx-lm": {"when": {"enabled": {"roles": ["llm"]}}, "models": []},
            "mlx-vlm": {"when": {"enabled": {"roles": ["llm"]}}, "models": []},
            "llama-cpp": {"when": {"enabled": {"roles": ["llm"]}}, "models": []},
            "ollama": {"when": {"enabled": {"roles": ["llm"]}}, "models": []},
        }
    }
    hf_empty = home / "sync-hf-empty.py"
    hf_empty.write_text(render_script(hf_template, local=empty_local))
    log.unlink()
    res = run_py(hf_empty, {"MOCK_HF_INSTALLED": installed_json})
    assert res.returncode == 0, res.stderr
    assert log.read_text().splitlines() == [
        "hf cache rm model/handy-computer/cohere-transcribe-2.0-gguf --yes",
        "hf cache rm model/org/lm-model --yes",
        "hf cache rm model/org/stale-model --yes",
    ]

    # HF: missing cache directory does not fail listing.
    missing_cache = home / "no-such-cache"
    log.unlink()
    res = run_py(hf_empty, {"HF_HUB_CACHE": str(missing_cache), "MOCK_HF_LS_FAIL": "1"})
    assert res.returncode == 0, res.stderr
    assert not log.exists()

    # Ollama: pull missing, match implicit :latest, prune undeclared.
    ollama_local = {
        "backends": {
            **empty_local["backends"],
            "ollama": {
                "when": {"enabled": {"roles": ["llm"]}},
                "models": ["llama3.2", "qwen3:8b"],
            },
        }
    }
    ollama_script = home / "sync-ollama.py"
    ollama_script.write_text(render_script(ollama_template, local=ollama_local))
    ast.parse(ollama_script.read_text())

    ollama_list = (
        "NAME              ID            SIZE    MODIFIED\n"
        "llama3.2:latest   a80c4f17acd5  2.0 GB  2 days ago\n"
        "old-model:7b      b91c4f17acd5  4.0 GB  5 days ago\n"
    )
    res = run_py(ollama_script, {"MOCK_OLLAMA_INSTALLED": ollama_list})
    assert res.returncode == 0, res.stderr
    assert log.read_text().splitlines() == [
        "ollama pull qwen3:8b",
        "ollama rm old-model:7b",
    ]

    # Ollama: failed pull must NOT prune existing models.
    log.unlink()
    res = run_py(
        ollama_script,
        {"MOCK_OLLAMA_INSTALLED": ollama_list, "MOCK_OLLAMA_PULL_FAIL": "1"},
    )
    assert res.returncode == 1
    assert log.read_text().splitlines() == ["ollama pull qwen3:8b"]

    # Ollama: missing binary is ok when 0 models declared, error when models declared.
    ollama_mock.unlink()
    ollama_empty = home / "sync-ollama-empty.py"
    ollama_empty.write_text(render_script(ollama_template, local=empty_local))
    res = run_py(ollama_empty, {"PATH": "/usr/bin:/bin"})
    assert res.returncode == 0, res.stderr
    res = run_py(ollama_script, {"PATH": "/usr/bin:/bin"})
    assert res.returncode == 1

# 6. Consumer integrations: omp, pi, gptel, handy, gitwatch, and git llm.
omp_llm = eval_template('{{ includeTemplate "llm/tool-config" (merge (dict "tool" "omp") $ctx) }}')
assert "mlx" in omp_llm["providers"]
assert omp_llm["providers"]["mlx"]["models"] == ["LiquidAI/LFM3-1.7B-MLX-4bit"]
assert omp_llm["default_models"]["tiny"] == "mlx/LiquidAI/LFM3-1.7B-MLX-4bit"
assert "mlx/LiquidAI/LFM3-1.7B-MLX-4bit" in omp_llm["enabled_models"]

# Non-llm hosts must drop mlx and fall back to cloud tiers (both iv and personal).
omp_work_iv = eval_template(
    '{{ includeTemplate "llm/tool-config" (merge (dict "tool" "omp") $ctx) }}',
    host_env="iv",
    roles=("work",),
)
assert "mlx" not in omp_work_iv["providers"]
assert not omp_work_iv["default_models"]["tiny"].startswith("mlx/")
assert not any(p.startswith("mlx/") for p in omp_work_iv["enabled_models"])

omp_personal_no_llm = eval_template(
    '{{ includeTemplate "llm/tool-config" (merge (dict "tool" "omp") $ctx) }}',
    host_env="personal",
    roles=("daily",),
)
assert "mlx" not in omp_personal_no_llm["providers"]
assert omp_personal_no_llm["default_models"]["tiny"].startswith("magpie/")

# Local backend model IDs containing cloud-family stems must bypass llm/floor-models verbatim.
omp_qwen_local = eval_template(
    '{{ includeTemplate "llm/tool-config" (merge (dict "tool" "omp") $ctx) }}',
    local={
        "backends": {
            "rapid-mlx": {
                "when": {"enabled": {"roles": ["llm"]}},
                "models": ["mlx-community/qwen3.5-9b-4bit"],
                "serve": {"model": "mlx-community/qwen3.5-9b-4bit", "port": 8000},
            },
            "mlx-lm": {"when": {"enabled": {"roles": ["llm"]}}, "models": []},
            "mlx-vlm": {"when": {"enabled": {"roles": ["llm"]}}, "models": []},
            "llama-cpp": {"when": {"enabled": {"roles": ["llm"]}}, "models": []},
            "ollama": {"when": {"enabled": {"roles": ["llm"]}}, "models": []},
        }
    },
)
assert "mlx/mlx-community/qwen3.5-9b-4bit" in omp_qwen_local["enabled_models"], omp_qwen_local["enabled_models"]

# Pi: mlx provider, enabledModels, and session_title_model.
pi_settings_tmpl = (root / "home/dot_pi/private_agent/modify_settings.json").read_text()
pi_prefix_llm = (
    '{{- $_ := set .chezmoi "stdin" "" -}}'
    '{{- $_ := set . "host_env" "personal" -}}'
    '{{- $_ := set . "roles" (list "llm") -}}'
    '{{- $_ := set .chezmoi "os" "darwin" -}}'
    '{{- $_ := set .chezmoi "arch" "arm64" -}}'
)
pi_settings_llm = json.loads(render(root, pi_settings_tmpl, prefix=pi_prefix_llm, env={"CI": "true", "GITHUB_ACTIONS": "true"}))
assert pi_settings_llm["session"]["titleGeneration"]["model"] == "mlx/LiquidAI/LFM3-1.7B-MLX-4bit"
assert "mlx/LiquidAI/LFM3-1.7B-MLX-4bit" in pi_settings_llm["enabledModels"]

pi_prefix_work = (
    '{{- $_ := set .chezmoi "stdin" "" -}}'
    '{{- $_ := set . "host_env" "iv" -}}'
    '{{- $_ := set . "roles" (list "work") -}}'
    '{{- $_ := set .chezmoi "os" "darwin" -}}'
    '{{- $_ := set .chezmoi "arch" "arm64" -}}'
)
pi_settings_work = json.loads(render(root, pi_settings_tmpl, prefix=pi_prefix_work, env={"CI": "true", "GITHUB_ACTIONS": "true"}))
assert not pi_settings_work["session"]["titleGeneration"]["model"].startswith("mlx/")
assert not any(p.startswith("mlx/") for p in pi_settings_work["enabledModels"])

# GPTel (Magit & Forge): small_models prefers MLX, and backend is registered on llm hosts.
gptel_backends_llm = eval_template('{{ includeTemplate "llm/gptel-backends" $ctx }}')
assert gptel_backends_llm["small_models"][0] == "MLX:LiquidAI/LFM3-1.7B-MLX-4bit"
assert any(b["alias"] == "mlx" for b in gptel_backends_llm["backends"])

# Handy: uses local mlx on llm hosts without needing pass secrets.
handy_tmpl = (
    root / "home/private_Library/Application Support/com.pais.handy/modify_private_settings_store.json"
).read_text()
handy_llm = json.loads(render(root, handy_tmpl, prefix=pi_prefix_llm, env={"CI": "true"}))
handy_settings = handy_llm["settings"]
assert handy_settings["post_process_models"]["custom"] == "DictionLabs/Raccoon-0.6B:q5_k_m"
assert handy_settings["post_process_api_keys"]["custom"] == "local"
assert handy_settings["post_process_selected_prompt_id"] == "default_improve_transcriptions"
custom_prov = next(p for p in handy_settings["post_process_providers"] if p["id"] == "custom")
assert custom_prov["base_url"] == "http://localhost:8080/v1"

# Handy preserves an explicit user-selected prompt id and fills in null ones.
handy_with_prompt = json.dumps({"settings": {"post_process_selected_prompt_id": "custom_prompt"}})
handy_keep_prefix = (
    '{{- $_ := set .chezmoi "stdin" ' + json.dumps(handy_with_prompt) + " -}}"
    '{{- $_ := set . "host_env" "personal" -}}'
    '{{- $_ := set . "roles" (list "llm") -}}'
    '{{- $_ := set .chezmoi "os" "darwin" -}}'
    '{{- $_ := set .chezmoi "arch" "arm64" -}}'
)
handy_kept = json.loads(render(root, handy_tmpl, prefix=handy_keep_prefix, env={"CI": "true"}))
assert handy_kept["settings"]["post_process_selected_prompt_id"] == "custom_prompt"

handy_null_prompt = json.dumps({
    "settings": {
        "post_process_selected_prompt_id": None,
        "post_process_prompts": [{"id": "only_prompt", "name": "Only"}],
    }
})
handy_null_prefix = (
    '{{- $_ := set .chezmoi "stdin" ' + json.dumps(handy_null_prompt) + " -}}"
    '{{- $_ := set . "host_env" "personal" -}}'
    '{{- $_ := set . "roles" (list "llm") -}}'
    '{{- $_ := set .chezmoi "os" "darwin" -}}'
    '{{- $_ := set .chezmoi "arch" "arm64" -}}'
)
handy_filled = json.loads(render(root, handy_tmpl, prefix=handy_null_prefix, env={"CI": "true"}))
assert handy_filled["settings"]["post_process_selected_prompt_id"] == "only_prompt"

# Handy handles null post_process_providers without crashing.
handy_null_providers = json.dumps({"settings": {"post_process_providers": None}})
handy_null_prov_prefix = (
    '{{- $_ := set .chezmoi "stdin" ' + json.dumps(handy_null_providers) + " -}}"
    '{{- $_ := set . "host_env" "personal" -}}'
    '{{- $_ := set . "roles" (list "llm") -}}'
    '{{- $_ := set .chezmoi "os" "darwin" -}}'
    '{{- $_ := set .chezmoi "arch" "arm64" -}}'
)
handy_prov_filled = json.loads(render(root, handy_tmpl, prefix=handy_null_prov_prefix, env={"CI": "true"}))
assert any(p["id"] == "custom" for p in handy_prov_filled["settings"]["post_process_providers"])

# Handy on non-llm host with CI=true (no pass secret) skips cleanly without writing mlx.
assert render(root, handy_tmpl, prefix=pi_prefix_work, env={"CI": "true"}) == ""

# Exercise Worktrunk message --stdin and gitwatch message without contacting providers.
commit_tmpl = (root / "home/bin/executable_git-llm.tmpl").read_text()
ci_env = {"CI": "true", "GITHUB_ACTIONS": "true"}
commit_src_llm = render_script(commit_tmpl, env=ci_env)
commit_src_work = render_script(commit_tmpl, roles=("work",), env=ci_env)
ast.parse(commit_src_llm)
ast.parse(commit_src_work)
local_model = "mlx/LiquidAI/LFM3-1.7B-MLX-4bit"


def render_git_llm(agents, *, host_env="personal", roles=("llm",), os_name="darwin", arch="arm64", expect_error=None):
    prefix = (
        '{{- $_ := set .llm.git_llm "agents" (fromJson ' + json.dumps(json.dumps(agents)) + ") -}}\n"
        '{{- $_ := set . "host_env" ' + json.dumps(host_env) + " -}}\n"
        '{{- $_ := set . "roles" (fromJson ' + json.dumps(json.dumps(list(roles))) + ") -}}\n"
        '{{- $_ := set .chezmoi "os" ' + json.dumps(os_name) + " -}}\n"
        '{{- $_ := set .chezmoi "arch" ' + json.dumps(arch) + " -}}\n"
    )
    result = capture(root, ["execute-template"], stdin=prefix + commit_tmpl, env=ci_env)
    if expect_error:
        assert result.returncode != 0 and expect_error in result.stderr, (expect_error, result.stderr)
        return ""
    assert result.returncode == 0, result.stderr
    ast.parse(result.stdout)
    return result.stdout


# Render-time validation rejects invalid selectors across scalar and candidate-list forms.
base_omp = {"message": "@tiny", "commit": "@smol", "ship": "@smol"}
base_pi = {"message": "local", "commit": "", "ship": ""}
for bad_agents, needle in (
    ({"omp": base_omp, "pi": {**base_pi, "message": "@tiny"}}, "OMP role"),
    ({"omp": base_omp, "pi": {**base_pi, "message": ["local", "@tiny"]}}, "OMP role"),
    ({"omp": {**base_omp, "commit": "-x"}, "pi": base_pi}, "invalid omp.commit"),
    ({"omp": base_omp, "pi": {**base_pi, "ship": ["local", "--push"]}}, "invalid pi.ship"),
    ({"omp": {**base_omp, "message": "   "}, "pi": base_pi}, "invalid omp.message"),
    ({"omp": base_omp, "pi": {**base_pi, "commit": "foo bar"}}, "invalid pi.commit"),
    ({"omp": {**base_omp, "commit": "iv/${missing_alias}"}, "pi": base_pi}, "unknown alias"),
    ({"omp": base_omp, "pi": {**base_pi, "message": ["local", "iv/${missing_alias}"]}}, "unknown alias"),
    ({"omp": base_omp, "pi": {**base_pi, "commit": []}}, "must not be empty"),
):
    render_git_llm(bad_agents, expect_error=needle)

candidate_agents = {
    "omp": {
        "message": ["@tiny"],
        "commit": "iv-codex/${gpt.luna}:medium",
        "ship": ["@spark", "@smol"],
    },
    "pi": {
        "message": ["local", "iv/${qwen}", "magpie/grok/${grok}:low"],
        "commit": ["iv-codex/${gpt.luna}:medium", "magpie/cursor/${composer}"],
        "ship": "",
    },
}
configured_personal_llm = render_git_llm(candidate_agents, host_env="personal", roles=("llm",))
configured_personal_daily = render_git_llm(candidate_agents, host_env="personal", roles=("daily",))
configured_iv_work = render_git_llm(candidate_agents, host_env="iv", roles=("work",))
configured_ci = render_git_llm(candidate_agents, host_env="ci", roles=("work",))

with tempfile.TemporaryDirectory() as tmp2:
    tdir = Path(tmp2)
    helper = tdir / "git-llm"
    helper.write_text(commit_src_llm)
    helper.chmod(0o755)
    call_log = tdir / "calls.jsonl"
    git_log = tdir / "git.jsonl"
    real_git = shutil.which("git")
    assert real_git
    repo = tdir / "org"
    writes = {
        "add", "commit", "push", "reset", "checkout", "switch", "restore",
        "clean", "stash", "merge", "rebase", "mv", "rm", "am", "cherry-pick", "revert",
    }

    agent_mock = tdir / "agent-mock"
    agent_mock.write_text(textwrap.dedent(r'''
        #!/usr/bin/env python3
        import json
        import os
        import sys

        stdin = sys.stdin.read()
        args = sys.argv[1:]
        log_path = os.environ["CALL_LOG"]
        previous = 0
        if os.path.exists(log_path):
            with open(log_path, encoding="utf-8") as handle:
                previous = sum(1 for line in handle if line.strip())
        record = {"bin": os.path.basename(sys.argv[0]), "argv": args, "stdin": stdin}
        with open(log_path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(record) + "\n")
        if args and args[0] == "commit":
            raise SystemExit(int(os.environ.get("MOCK_CODE", "0")))
        expect = os.environ.get("EXPECT_STDIN", "")
        if expect and expect not in stdin:
            sys.stderr.write("stdin missing expected text\n")
            raise SystemExit(3)
        code = os.environ.get("MOCK_CODE", "")
        if code:
            sys.stderr.write("mock failed\n")
            raise SystemExit(int(code))
        fail_first = int(os.environ.get("MOCK_FAIL_FIRST", "0"))
        if previous < fail_first:
            sys.stderr.write("mock failed\n")
            raise SystemExit(1)
        if os.environ.get("MOCK_FAIL") == "1":
            sys.stderr.write("mock failed\n")
            raise SystemExit(1)
        case = os.environ.get("MOCK_CASE", "")
        if case == "fenced":
            sys.stdout.write("<think>plan</think>\n```text\nSubject: docs(org): update daily notes\n```\n")
        elif case == "unclosed":
            sys.stdout.write("Here is the commit:\n```text\nSubject: \"docs: update\"\n```\n<think>cut off")
        elif case == "long":
            sys.stdout.write("x" * 90 + "\n")
        elif case == "body":
            sys.stdout.write("feat: title\n\nbody line\n")
        elif case == "subject":
            sys.stdout.write("Subject: docs(org): update daily notes\nextra text\n")
        else:
            sys.stdout.write(os.environ.get("MOCK_REPLY", "docs(org): update daily notes"))
    ''').lstrip("\n"))
    agent_mock.chmod(0o755)
    (tdir / "omp").symlink_to(agent_mock)
    (tdir / "pi").symlink_to(agent_mock)
    git_wrap = tdir / "git"
    git_wrap.write_text(textwrap.dedent(r'''
        #!/usr/bin/env python3
        import json
        import os
        import sys

        with open(os.environ["GIT_LOG"], "a", encoding="utf-8") as handle:
            handle.write(json.dumps(sys.argv[1:]) + "\n")
        real = os.environ["REAL_GIT"]
        os.execv(real, [real, *sys.argv[1:]])
    ''').lstrip("\n"))
    git_wrap.chmod(0o755)

    def load_jsonl(path):
        if not path.exists() or not path.read_text():
            return []
        return [json.loads(line) for line in path.read_text().splitlines() if line]

    def calls():
        return load_jsonl(call_log)

    def git_argv():
        return load_jsonl(git_log)

    def git_cmds():
        return [item[0] for item in git_argv() if item]

    def assert_no_git_writes():
        found = set(git_cmds()) & writes
        assert not found, git_argv()

    def selected_model(call):
        argv = call["argv"]
        if "--model" not in argv:
            return None
        return argv[argv.index("--model") + 1]

    def assert_model(call, agent, model):
        assert call["bin"] == agent, call
        assert selected_model(call) == model
        if agent == "pi" and model is None:
            joined = " ".join(call["argv"])
            assert "@tiny" not in joined and "@smol" not in joined

    def run(args, *, subcommand="llm", cwd=None, input=None, env_agent=None, env_model=None, fail=False, fail_first=0, case="", expect="", reply=None, mock_code=None, extra=None):
        env = {
            "HOME": str(tdir),
            "PATH": f"{tdir}{os.pathsep}{os.environ.get('PATH', '/usr/bin:/bin')}",
            "GIT_EXEC_PATH": str(tdir),
            "CALL_LOG": str(call_log),
            "GIT_LOG": str(git_log),
            "REAL_GIT": real_git,
        }
        if env_agent is not None:
            env["LLM_COMMIT_AGENT"] = env_agent
        if env_model is not None:
            env["LLM_COMMIT_MODEL"] = env_model
        if fail:
            env["MOCK_FAIL"] = "1"
        if fail_first:
            env["MOCK_FAIL_FIRST"] = str(fail_first)
        if case:
            env["MOCK_CASE"] = case
        if expect:
            env["EXPECT_STDIN"] = expect
        if reply is not None:
            env["MOCK_REPLY"] = reply
        if mock_code is not None:
            env["MOCK_CODE"] = str(mock_code)
        if extra:
            env.update(extra)
        call_log.write_text("")
        git_log.write_text("")
        return subprocess.run(
            ["git", subcommand, *args],
            cwd=cwd,
            input="" if input is None else input,
            env=env,
            text=True,
            capture_output=True,
            check=False,
        )

    def git(*args, cwd=None):
        return subprocess.run([real_git, *args], cwd=cwd or repo, capture_output=True, text=True, check=True)

    def head():
        return git("rev-parse", "HEAD").stdout.strip()

    def status():
        return git("status", "--short").stdout

    def porcelain():
        return subprocess.run(
            [real_git, "-c", "core.quotePath=false", "status", "--porcelain=v1", "--untracked-files=all"],
            cwd=repo, capture_output=True, text=True, check=True,
        ).stdout

    def subject():
        return git("log", "-1", "--format=%s").stdout.strip()

    def publish():
        bare = tdir / "upstream.git"
        if bare.exists():
            shutil.rmtree(bare)
        subprocess.run([real_git, "init", "-q", "--bare", "-b", "main", str(bare)], check=True)
        subprocess.run([real_git, "remote", "remove", "origin"], cwd=repo, check=False, stderr=subprocess.DEVNULL)
        subprocess.run([real_git, "remote", "add", "origin", str(bare)], cwd=repo, check=True)
        subprocess.run([real_git, "push", "-q", "-u", "origin", "HEAD"], cwd=repo, check=True)

    def make_repo():
        if repo.exists():
            shutil.rmtree(repo)
        repo.mkdir()
        subprocess.run([real_git, "init", "-q", "-b", "main"], cwd=repo, check=True)
        git("config", "user.email", "test@example.com")
        git("config", "user.name", "Test")
        git("config", "commit.gpgsign", "false")
        git("config", "core.hooksPath", str(repo / ".git/hooks"))
        (repo / "inbox.org").write_text("* TODO initial\n")
        git("add", "inbox.org")
        git("commit", "-q", "-m", "init")

    def stage(name, content):
        (repo / name).write_text(content)
        git("add", name)

    def dirty(name, content):
        (repo / name).write_text(content)

    # Usage failures never call an agent.
    for bad in ([], ["commit", "--stdin"], ["--agent", "claude", "message"], ["nosuch"]):
        result = run(bad)
        assert result.returncode == 2, (bad, result.returncode, result.stderr)
        assert calls() == []
    # Git rewrites "git llm --help" into a man-page lookup. -h reaches argparse;
    # invoking git-llm directly still accepts --help.
    result = run(["-h"])
    assert result.returncode == 0, result.stderr
    assert "usage: git llm" in result.stdout
    assert "message" in result.stdout and "commit" in result.stdout and "ship" in result.stdout
    assert calls() == []
    direct = subprocess.run(
        [str(helper), "--help"],
        cwd=tdir,
        env={"HOME": str(tdir), "PATH": os.environ.get("PATH", "/usr/bin:/bin")},
        text=True,
        capture_output=True,
        check=False,
    )
    assert direct.returncode == 0, direct.stderr
    assert "usage: git llm" in direct.stdout
    assert "message" in direct.stdout and "commit" in direct.stdout and "ship" in direct.stdout
    result = run(["--ag", "omp", "message"])
    assert result.returncode != 0 and calls() == []
    result = run(["message"], env_agent="nope")
    assert result.returncode == 2, result.stderr
    assert "omp or pi" in result.stderr
    assert calls() == []
    result = run(["message", "--stdin"], input=" \n")
    assert result.returncode == 1
    assert result.stdout == ""
    assert calls() == []

    # Worktrunk: default omp @tiny, strip think/fences, keep the full message.
    result = run(["message", "--stdin"], input="Write a commit message\n", case="fenced")
    assert result.returncode == 0, result.stderr
    assert result.stdout == "Subject: docs(org): update daily notes\n"
    assert "<think>" not in result.stdout and "```" not in result.stdout
    assert len(calls()) == 1
    assert_model(calls()[0], "omp", "@tiny")

    result = run(["message", "--stdin"], input="Write a commit message\n", fail_first=1, case="body")
    assert result.returncode == 0, result.stderr
    assert result.stdout == "feat: title\n\nbody line\n"
    assert len(calls()) == 2
    assert_model(calls()[0], "omp", "@tiny")
    assert_model(calls()[1], "omp", None)

    # Explicit --model beats the environment and is not retried. Env pins are not retried either.
    result = run(
        ["message", "--stdin", "--model", "pin/model"],
        input="Write a commit message\n",
        env_model="@tiny",
        fail_first=1,
    )
    assert result.returncode != 0
    assert result.stdout == ""
    assert len(calls()) == 1
    assert_model(calls()[0], "omp", "pin/model")
    result = run(["message", "--stdin"], input="Write a commit message\n", env_model="env/model", fail_first=1)
    assert result.returncode != 0 and result.stdout == ""
    assert len(calls()) == 1
    assert_model(calls()[0], "omp", "env/model")

    # Pi message prefers the rendered local model, then Pi's own default. No OMP alias.
    result = run(["message", "--stdin", "--agent", "pi"], input="Write a commit message\n", fail_first=1, case="body")
    assert result.returncode == 0, result.stderr
    assert len(calls()) == 2
    assert_model(calls()[0], "pi", local_model)
    assert_model(calls()[1], "pi", None)
    result = run(
        ["--model=flag/model", "message", "--stdin", "--agent=pi"],
        input="Write\n",
        env_model=local_model,
        env_agent="omp",
        fail_first=1,
    )
    assert result.returncode != 0 and result.stdout == ""
    assert len(calls()) == 1
    assert_model(calls()[0], "pi", "flag/model")

    # gitwatch: one subject on stdout, no git writes, timestamp when generation fails.
    empty = tdir / "empty"
    empty.mkdir()
    result = run(["message"], cwd=empty)
    assert result.returncode == 0 and result.stderr == ""
    assert result.stdout.startswith("Scripted auto-commit on change (")
    assert result.stdout.endswith(" by gitwatch\n") and result.stdout.count("\n") == 1
    assert calls() == []

    make_repo()
    dirty("inbox.org", "* TODO initial\n* TODO buy milk\n")
    before = head()
    result = run(["message"], cwd=repo, expect="buy milk", case="subject")
    assert result.returncode == 0, result.stderr
    assert result.stdout == "docs(org): update daily notes\n"
    assert result.stderr == ""
    assert head() == before and "buy milk" in (repo / "inbox.org").read_text()
    assert_no_git_writes()
    assert len(calls()) == 1 and "buy milk" in calls()[0]["stdin"]
    assert_model(calls()[0], "omp", "@tiny")

    result = run(["message", "--model", "flag/model"], cwd=repo, env_model="env/model", expect="buy milk", reply="flag subject")
    assert result.returncode == 0 and result.stdout == "flag subject\n"
    assert len(calls()) == 1
    assert_model(calls()[0], "omp", "flag/model")
    result = run(["message"], cwd=repo, env_model="mlx/test", expect="buy milk", case="subject")
    assert result.stdout == "docs(org): update daily notes\n"
    assert_model(calls()[0], "omp", "mlx/test")
    result = run(["--agent", "omp", "message"], cwd=repo, env_agent="pi", expect="buy milk", case="subject")
    assert_model(calls()[0], "omp", "@tiny")

    result = run(["message", "--agent", "pi"], cwd=repo, expect="buy milk", case="subject")
    assert result.stdout == "docs(org): update daily notes\n"
    assert_model(calls()[0], "pi", local_model)
    result = run(["message", "--agent", "pi"], cwd=repo, expect="buy milk", fail=True)
    assert result.returncode == 0 and result.stderr == ""
    assert result.stdout.startswith("Scripted auto-commit on change (")
    assert len(calls()) == 1
    assert_model(calls()[0], "pi", local_model)
    assert head() == before
    assert_no_git_writes()

    result = run(["message"], cwd=repo, fail=True, expect="buy milk")
    assert result.returncode == 0 and result.stderr == ""
    assert result.stdout.startswith("Scripted auto-commit on change (")
    assert len(calls()) == 1 and "buy milk" in calls()[0]["stdin"]

    payload = f"$(touch {tdir / 'pwned'})"
    dirty("inbox.org", f"* TODO $(touch {tdir / 'pwned-diff'})\n")
    result = run(["message", "--model", payload], cwd=repo, reply="safe subject")
    assert result.returncode == 0, result.stderr
    assert result.stdout == "safe subject\n"
    assert not (tdir / "pwned").exists() and not (tdir / "pwned-diff").exists()
    assert calls()[0]["argv"][calls()[0]["argv"].index("--model") + 1] == payload
    assert "pwned-diff" in calls()[0]["stdin"]

    result = run(["message"], cwd=repo, case="unclosed")
    assert result.returncode == 0 and result.stdout == "docs: update\n", repr(result.stdout)
    result = run(["message"], cwd=repo, case="long")
    assert result.returncode == 0 and result.stdout == ("x" * 72) + "\n"
    (repo / "raw.bin").write_bytes(b"hello\xff\xfe\n")
    git("add", "raw.bin")
    result = run(["message"], cwd=repo, reply="feat: handle binary diff")
    assert result.returncode == 0, result.stderr
    assert result.stdout == "feat: handle binary diff\n"
    assert head() == before
    assert_no_git_writes()

    # Manual actions: staged changes or abort, including git errors. No auto-add.
    make_repo()
    before = head()
    result = run(["commit"], cwd=repo)
    assert result.returncode != 0 and "Nothing staged" in result.stderr
    assert calls() == [] and head() == before
    dirty("inbox.org", "* TODO initial\nUNSTAGED_ONLY\n")
    result = run(["ship"], cwd=repo)
    assert result.returncode != 0 and "Nothing staged" in result.stderr
    assert calls() == [] and head() == before
    assert "UNSTAGED_ONLY" in (repo / "inbox.org").read_text()
    assert "inbox.org" in status()
    result = run(["commit"], cwd=empty)
    assert result.returncode > 1 and calls() == [] and "Nothing staged" not in result.stderr
    stage("go.org", "go\n")
    bogus = tdir / "not-git"
    bogus.write_text("x")
    result = run(["commit"], cwd=repo, extra={"GIT_DIR": str(bogus)})
    assert result.returncode > 1, (result.returncode, result.stderr)
    assert calls() == [] and result.stderr.strip()
    assert head() == before

    make_repo()
    dirty("inbox.org", "* TODO initial\nUNSTAGED_TOKEN\n")
    stage("staged.org", "STAGED_TOKEN\n")
    before = head()
    before_status = status()
    result = run(["commit"], cwd=repo)
    assert result.returncode == 0, result.stderr
    assert len(calls()) == 1
    assert calls()[0]["bin"] == "omp"
    assert selected_model(calls()[0]) == "@smol"
    assert "--no-changelog" in calls()[0]["argv"] and "--push" not in calls()[0]["argv"]
    assert head() == before and status() == before_status
    assert_no_git_writes()
    result = run(["ship"], cwd=repo)
    assert calls()[0]["bin"] == "omp"
    assert selected_model(calls()[0]) == "@smol"
    assert "--no-changelog" in calls()[0]["argv"] and "--push" not in calls()[0]["argv"]
    assert result.returncode != 0
    assert head() == before
    assert "push" in git_cmds() and "fetch" not in git_cmds() and "pull" not in git_cmds()
    publish()
    ship_bin = tdir / "git-ship"
    ship_bin.write_text((root / "home/bin/executable_git-ship").read_text())
    ship_bin.chmod(0o755)
    result = run([], subcommand="ship", cwd=repo)
    assert result.returncode == 0, result.stderr
    assert calls()[0]["bin"] == "omp"
    assert "--push" not in calls()[0]["argv"] and "--no-changelog" in calls()[0]["argv"]
    assert git_cmds().count("push") == 1 and "pull" not in git_cmds()
    assert head() == before
    result = run(
        ["ship", "--agent", "omp", "--model", "pin/model"],
        cwd=repo,
        env_model="env/model",
        env_agent="pi",
    )
    assert result.returncode == 0
    assert len(calls()) == 1
    assert calls()[0]["bin"] == "omp"
    assert selected_model(calls()[0]) == "pin/model"
    assert "--push" not in calls()[0]["argv"]
    assert git_cmds().count("push") == 1 and "pull" not in git_cmds()
    result = run(["ship"], cwd=repo, mock_code=7)
    assert result.returncode == 7
    assert head() == before
    assert_no_git_writes()

    result = run(["commit", "--agent", "pi"], cwd=repo, reply="feat: staged only")
    assert result.returncode == 0, result.stderr
    assert len(calls()) == 1
    assert_model(calls()[0], "pi", "magpie/cursor/composer-2.5")
    assert "STAGED_TOKEN" in calls()[0]["stdin"] and "UNSTAGED_TOKEN" not in calls()[0]["stdin"]
    assert "STAGED_TOKEN" not in " ".join(calls()[0]["argv"])
    assert subject() == "feat: staged only"
    assert "UNSTAGED_TOKEN" in (repo / "inbox.org").read_text()
    assert "UNSTAGED_TOKEN" not in git("show", "HEAD:inbox.org").stdout
    assert "STAGED_TOKEN" in git("show", "HEAD:staged.org").stdout
    assert " M inbox.org" in status()
    logged = git_argv()
    assert logged[0] == ["llm", "commit", "--agent", "pi"], logged
    cmds = git_cmds()
    assert cmds.count("commit") == 1 and "push" not in cmds and "add" not in cmds

    msg_payload = f"$(touch {tdir / 'pwned-msg'})"
    stage("note.org", "note\n")
    result = run(["commit", "--agent", "pi"], cwd=repo, reply=msg_payload)
    assert result.returncode == 0, result.stderr
    assert not (tdir / "pwned-msg").exists()
    assert subject() == msg_payload
    assert "push" not in git_cmds()

    make_repo()
    stage("one.org", "one\n")
    before = head()
    rejected = (
        (["ship", "--model", "--push"], {}),
        (["ship", "--model=--push"], {}),
        (["commit", "--model", "   "], {}),
        (["commit", "--agent", "pi", "--model", "@smol"], {"env_model": "other/model"}),
        (["commit", "--agent", "pi"], {"env_model": "@tiny"}),
    )
    for args, extra in rejected:
        result = run(args, cwd=repo, **extra)
        assert result.returncode != 0, (args, result.returncode, result.stderr)
        assert result.stderr.strip(), args
        assert calls() == [], args
        assert head() == before, args
        assert "commit" not in git_cmds() and "push" not in git_cmds() and "add" not in git_cmds(), args

    make_repo()
    stage("one.org", "one\n")
    before = head()
    result = run(["ship", "--agent", "pi"], cwd=repo, fail=True)
    assert result.returncode != 0
    assert head() == before
    assert "commit" not in git_cmds() and "push" not in git_cmds() and "add" not in git_cmds()
    assert len(calls()) == 1
    assert_model(calls()[0], "pi", "magpie/cursor/composer-2.5")

    hook = repo / ".git/hooks/pre-commit"
    hook.write_text("#!/bin/sh\nexit 1\n")
    hook.chmod(0o755)
    stage("two.org", "two\n")
    result = run(["ship", "--agent", "pi"], cwd=repo, reply="feat: should not land")
    assert result.returncode != 0, result.stderr
    assert head() == before
    assert "commit" in git_cmds() and "push" not in git_cmds()
    hook.unlink()

    stage("three.org", "three\n")
    subprocess.run([real_git, "remote", "add", "origin", str(tdir / "missing.git")], cwd=repo, check=True)
    result = run(["ship", "--agent", "pi"], cwd=repo, reply="feat: push fails")
    assert result.returncode != 0, result.stderr
    assert subject() == "feat: push fails"
    cmds = git_cmds()
    assert "add" not in cmds and cmds.index("commit") < cmds.index("push")

    make_repo()
    dirty("inbox.org", "* TODO initial\nUNSTAGED_TOKEN\n")
    stage("staged.org", "STAGED_TOKEN\n")
    bare = tdir / "remote.git"
    subprocess.run([real_git, "init", "-q", "--bare", "-b", "main", str(bare)], check=True)
    subprocess.run([real_git, "remote", "add", "origin", str(bare)], cwd=repo, check=True)
    subprocess.run([real_git, "push", "-q", "-u", "origin", "HEAD"], cwd=repo, check=True)
    result = run(["ship", "--agent", "pi"], cwd=repo, reply="feat: shipped")
    assert result.returncode == 0, result.stderr
    assert subject() == "feat: shipped"
    remote_subject = subprocess.run(
        [real_git, "--git-dir", str(bare), "log", "-1", "--format=%s"],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    assert remote_subject == "feat: shipped"
    remote_inbox = subprocess.run(
        [real_git, "--git-dir", str(bare), "show", "HEAD:inbox.org"],
        capture_output=True, text=True, check=True,
    ).stdout
    assert "UNSTAGED_TOKEN" not in remote_inbox
    assert "UNSTAGED_TOKEN" in (repo / "inbox.org").read_text()
    assert git_cmds().count("push") == 1 and "add" not in git_cmds()

    def clone_of(bare):
        other = tdir / "other"
        if other.exists():
            shutil.rmtree(other)
        subprocess.run([real_git, "clone", "-q", str(bare), str(other)], check=True)
        subprocess.run([real_git, "config", "user.email", "test@example.com"], cwd=other, check=True)
        subprocess.run([real_git, "config", "user.name", "Test"], cwd=other, check=True)
        subprocess.run([real_git, "config", "commit.gpgsign", "false"], cwd=other, check=True)
        return other

    def remote_log(bare):
        return subprocess.run(
            [real_git, "--git-dir", str(bare), "log", "--format=%s"],
            capture_output=True, text=True, check=True,
        ).stdout.splitlines()

    # Remote gained a commit after our upstream was current: rebase, then push.
    make_repo()
    stage("base.org", "base\n")
    git("commit", "-q", "-m", "base")
    ahead = tdir / "ahead.git"
    subprocess.run([real_git, "init", "-q", "--bare", "-b", "main", str(ahead)], check=True)
    subprocess.run([real_git, "remote", "add", "origin", str(ahead)], cwd=repo, check=True)
    subprocess.run([real_git, "push", "-q", "-u", "origin", "HEAD"], cwd=repo, check=True)
    other = clone_of(ahead)
    (other / "remote.org").write_text("from remote\n")
    subprocess.run([real_git, "add", "remote.org"], cwd=other, check=True)
    subprocess.run([real_git, "commit", "-q", "-m", "remote commit"], cwd=other, check=True)
    subprocess.run([real_git, "push", "-q"], cwd=other, check=True)
    dirty("inbox.org", "* TODO initial\nUNSTAGED_TOKEN\n")
    stage("local.org", "from local\n")
    result = run(["ship", "--agent", "pi"], cwd=repo, reply="feat: local")
    assert result.returncode == 0, result.stderr
    assert subject() == "feat: local"
    assert remote_log(ahead)[:2] == ["feat: local", "remote commit"]
    assert "pull" in git_cmds() and git_cmds().count("push") == 2
    shown = subprocess.run(
        [real_git, "--git-dir", str(ahead), "show", "HEAD:local.org"],
        capture_output=True, text=True, check=True,
    ).stdout
    assert shown == "from local\n"
    remote_inbox = subprocess.run(
        [real_git, "--git-dir", str(ahead), "show", "HEAD:inbox.org"],
        capture_output=True, text=True, check=True,
    ).stdout
    assert "UNSTAGED_TOKEN" not in remote_inbox
    assert "UNSTAGED_TOKEN" in (repo / "inbox.org").read_text()

    # Rebase applies; the autostash then conflicts. pull exits 0 with unmerged
    # paths, so ship must not push again and must not abort the new commit.
    make_repo()
    stage("f.txt", "base\n")
    git("commit", "-q", "-m", "base")
    stash_bare = tdir / "stash.git"
    subprocess.run([real_git, "init", "-q", "--bare", "-b", "main", str(stash_bare)], check=True)
    subprocess.run([real_git, "remote", "add", "origin", str(stash_bare)], cwd=repo, check=True)
    subprocess.run([real_git, "push", "-q", "-u", "origin", "HEAD"], cwd=repo, check=True)
    other = clone_of(stash_bare)
    (other / "f.txt").write_text("remote-line\n")
    subprocess.run([real_git, "add", "f.txt"], cwd=other, check=True)
    subprocess.run([real_git, "commit", "-q", "-m", "remote"], cwd=other, check=True)
    subprocess.run([real_git, "push", "-q"], cwd=other, check=True)
    stage("g.txt", "local\n")
    dirty("f.txt", "local-dirty\n")
    result = run(["ship", "--agent", "pi"], cwd=repo, reply="feat: beside")
    assert result.returncode != 0, result.stderr
    assert "restoring unstaged changes left conflicts" in result.stderr
    assert subject() == "feat: beside"
    assert remote_log(stash_bare)[0] == "remote"
    assert git_cmds().count("push") == 1 and "pull" in git_cmds()
    assert ["rebase", "--abort"] not in git_argv()
    assert "local-dirty" in (repo / "f.txt").read_text() or "remote-line" in (repo / "f.txt").read_text()
    unmerged = subprocess.run([real_git, "ls-files", "-u"], cwd=repo, capture_output=True, text=True, check=True)
    assert unmerged.stdout.strip()
    rebase = subprocess.run([real_git, "rev-parse", "-q", "--verify", "REBASE_HEAD"], cwd=repo, capture_output=True, text=True)
    assert rebase.returncode != 0

    # A hook rejects the push: do not fetch or rebase.
    make_repo()
    stage("keep.org", "keep\n")
    git("commit", "-q", "-m", "base")
    hook_bare = tdir / "hook.git"
    subprocess.run([real_git, "init", "-q", "--bare", "-b", "main", str(hook_bare)], check=True)
    subprocess.run([real_git, "remote", "add", "origin", str(hook_bare)], cwd=repo, check=True)
    subprocess.run([real_git, "push", "-q", "-u", "origin", "HEAD"], cwd=repo, check=True)
    hook = hook_bare / "hooks" / "pre-receive"
    hook.write_text("#!/bin/sh\nexit 1\n")
    hook.chmod(0o755)
    stage("extra.org", "extra\n")
    result = run(["ship", "--agent", "pi"], cwd=repo, reply="feat: rejected")
    assert result.returncode != 0, result.stderr
    assert subject() == "feat: rejected"
    assert remote_log(hook_bare)[:2] == ["base", "init"]
    assert "fetch" not in git_cmds() and "pull" not in git_cmds() and "rebase" not in git_cmds()
    assert git_cmds().count("push") == 1

    # Triangular workflow: push to a fork while tracking upstream.
    # Both repos advanced independently. A fork rejection must never
    # rewrite the local commit onto upstream.
    make_repo()
    stage("base.org", "base\n")
    git("commit", "-q", "-m", "base")
    base = head()
    upstream = tdir / "tri-upstream.git"
    fork = tdir / "tri-fork.git"
    for name, bare in (("upstream", upstream), ("fork", fork)):
        subprocess.run([real_git, "init", "-q", "--bare", "-b", "main", str(bare)], check=True)
        git("remote", "add", name, str(bare))
        git("push", "-q", name, "HEAD:main")
    git("branch", "--set-upstream-to=upstream/main")
    git("config", "remote.pushDefault", "fork")
    git("config", "push.default", "current")
    for bare in (upstream, fork):
        other = clone_of(bare)
        (other / "remote.org").write_text(f"{bare.name}\n")
        git("add", "remote.org", cwd=other)
        git("commit", "-q", "-m", "remote edit", cwd=other)
        git("push", "-q", cwd=other)
        shutil.rmtree(other)
    stage("local.org", "local\n")
    result = run(["ship", "--agent", "pi"], cwd=repo, reply="feat: triangle")
    assert result.returncode != 0, result.stderr
    assert subject() == "feat: triangle"
    assert git("rev-parse", "HEAD^").stdout.strip() == base
    assert "fetch" not in git_cmds() and "pull" not in git_cmds()
    assert git_cmds().count("push") == 1
    # A single remote name with a different pushurl is triangular too.
    git("config", "--unset", "remote.pushDefault")
    git("config", "remote.upstream.pushurl", str(fork))
    before = head()
    result = run(["ship", "--agent", "omp"], cwd=repo)
    assert result.returncode != 0, result.stderr
    assert head() == before and "pull" not in git_cmds() and "fetch" not in git_cmds()

    # Overlapping remote edit: abort the rebase and keep the local commit.
    make_repo()
    stage("same.org", "base\n")
    git("commit", "-q", "-m", "base")
    clash = tdir / "clash.git"
    subprocess.run([real_git, "init", "-q", "--bare", "-b", "main", str(clash)], check=True)
    subprocess.run([real_git, "remote", "add", "origin", str(clash)], cwd=repo, check=True)
    subprocess.run([real_git, "push", "-q", "-u", "origin", "HEAD"], cwd=repo, check=True)
    other = clone_of(clash)
    (other / "same.org").write_text("remote\n")
    subprocess.run([real_git, "add", "same.org"], cwd=other, check=True)
    subprocess.run([real_git, "commit", "-q", "-m", "remote edit"], cwd=other, check=True)
    subprocess.run([real_git, "push", "-q"], cwd=other, check=True)
    stage("same.org", "local\n")
    result = run(["ship", "--agent", "pi"], cwd=repo, reply="feat: local edit")
    assert result.returncode != 0, result.stderr
    assert remote_log(clash)[0] == "remote edit"
    assert "pull" in git_cmds() and ["rebase", "--abort"] in git_argv() and git_cmds().count("push") == 1
    assert subject() == "feat: local edit"
    assert git("status", "--porcelain").stdout == ""
    rebase = subprocess.run([real_git, "rev-parse", "-q", "--verify", "REBASE_HEAD"], cwd=repo, capture_output=True, text=True)
    assert rebase.returncode != 0

    # --all / --staged: index scope, non-TTY refusal, and agent confirm digest.
    for args, sub in (
        (["message", "-a"], "llm"),
        (["message", "--staged"], "llm"),
        (["commit", "--all", "--staged"], "llm"),
        (["ship", "--staged", "--all"], "llm"),
        (["-a", "--staged"], "ship"),
    ):
        result = run(args, subcommand=sub, cwd=empty)
        assert result.returncode == 2, (args, result.returncode, result.stderr)
        assert result.stdout == ""
        assert calls() == [], args
        assert_no_git_writes()
    assert "staging options require commit or ship" in run(["message", "--all"], cwd=empty).stderr
    assert "not allowed" in run(["commit", "--all", "--staged"], cwd=empty).stderr

    make_repo()
    before = head()
    for action in ("commit", "ship"):
        for scope in ([], ["-a"], ["--staged"]):
            result = run([action, *scope], cwd=repo)
            assert result.returncode == 1 and "Nothing staged" in result.stderr
            assert not calls() and head() == before
            assert_no_git_writes()

    stage("gone.org", "gone\n")
    git("commit", "-q", "-m", "track")
    before = head()
    (repo / "gone.org").unlink()
    dirty("inbox.org", "* TODO initial\nDIRTY\n")
    (repo / "extra.org").write_text("EXTRA\n")
    listed = porcelain()
    hint = "Nothing staged. Use -a or --all to include these changes:\n" + listed
    for action in ("commit", "ship"):
        result = run([action], cwd=repo)
        assert result.returncode == 3, (action, result.returncode, result.stderr)
        assert result.stdout == "" and result.stderr == hint, result.stderr
        assert calls() == []
        assert_no_git_writes()
        assert head() == before and porcelain() == listed
    for action in ("commit", "ship"):
        result = run([action, "--staged"], cwd=repo)
        assert result.returncode == 1, (action, result.returncode, result.stderr)
        assert result.stdout == ""
        assert result.stderr == "Nothing staged. Stage changes before committing.\n"
        assert calls() == []
        assert_no_git_writes()
        assert head() == before and porcelain() == listed

    stage("staged.org", "STAGED_TOKEN\n")
    result = run(
        ["commit", "--staged", "--agent", "pi", "--model", "pin/model"],
        cwd=repo, reply="feat: staged only",
    )
    assert result.returncode == 0, result.stderr
    assert_model(calls()[0], "pi", "pin/model")
    assert subject() == "feat: staged only"
    assert git("show", "HEAD:staged.org").stdout == "STAGED_TOKEN\n"
    assert git("show", "HEAD:inbox.org").stdout == "* TODO initial\n"
    assert "gone.org" in git("ls-tree", "-r", "--name-only", "HEAD").stdout.splitlines()
    assert "extra.org" not in git("ls-tree", "-r", "--name-only", "HEAD").stdout
    assert "DIRTY" in (repo / "inbox.org").read_text() and not (repo / "gone.org").exists()
    assert "STAGED_TOKEN" in calls()[0]["stdin"] and "DIRTY" not in calls()[0]["stdin"]
    assert "EXTRA" not in calls()[0]["stdin"]
    assert "add" not in git_cmds() and "push" not in git_cmds()
    stage("more.org", "MORE\n")
    staged_head = head()
    result = run(["ship", "--staged", "--model", "pin/model"], cwd=repo)
    assert result.returncode != 0
    assert calls()[0]["bin"] == "omp" and selected_model(calls()[0]) == "pin/model"
    assert "--push" not in calls()[0]["argv"] and "--no-changelog" in calls()[0]["argv"]
    assert head() == staged_head and git("diff", "--cached", "--name-only").stdout == "more.org\n"
    assert "add" not in git_cmds() and "push" in git_cmds() and "pull" not in git_cmds()
    assert "DIRTY" in (repo / "inbox.org").read_text() and not (repo / "gone.org").exists()
    assert (repo / "extra.org").read_text() == "EXTRA\n"

    def mixed_worktree():
        make_repo()
        stage("gone.org", "gone\n")
        git("commit", "-q", "-m", "base")
        stage("staged.org", "STAGED_TOKEN\n")
        stage("both.org", "BOTH_STAGED\n")
        dirty("both.org", "BOTH_WORKTREE\n")
        dirty("inbox.org", "* TODO initial\nMODIFIED_TOKEN\n")
        (repo / "gone.org").unlink()
        (repo / "new.org").write_text("UNTRACKED_TOKEN\n")

    mixed_worktree()
    before = head()
    result = run(["commit", "--all", "--model", "pin/model"], cwd=repo)
    assert result.returncode == 0, result.stderr
    assert len(calls()) == 1
    assert calls()[0]["bin"] == "omp" and selected_model(calls()[0]) == "pin/model"
    assert "--no-changelog" in calls()[0]["argv"] and "--push" not in calls()[0]["argv"]
    assert head() == before
    assert "commit" not in git_cmds() and "push" not in git_cmds() and "add" in git_cmds()
    assert git("show", ":staged.org").stdout == "STAGED_TOKEN\n"
    assert git("show", ":both.org").stdout == "BOTH_WORKTREE\n"
    assert git("show", ":inbox.org").stdout == "* TODO initial\nMODIFIED_TOKEN\n"
    assert git("show", ":new.org").stdout == "UNTRACKED_TOKEN\n"
    assert "D\tgone.org" in git("diff", "--cached", "--name-status").stdout
    assert "MODIFIED_TOKEN" not in git("show", "HEAD:inbox.org").stdout
    assert "gone.org" in git("ls-tree", "-r", "--name-only", "HEAD").stdout.splitlines()
    assert git("diff").stdout == ""
    assert git("ls-files", "--others", "--exclude-standard").stdout == ""

    mixed_worktree()
    bare = tdir / "all.git"
    subprocess.run([real_git, "init", "-q", "--bare", "-b", "main", str(bare)], check=True)
    subprocess.run([real_git, "remote", "add", "origin", str(bare)], cwd=repo, check=True)
    subprocess.run([real_git, "push", "-q", "-u", "origin", "HEAD"], cwd=repo, check=True)
    result = run(
        ["ship", "--all", "--agent", "pi", "--model", "pin/model"],
        cwd=repo, reply="feat: all",
    )
    assert result.returncode == 0, result.stderr
    assert len(calls()) == 1
    assert_model(calls()[0], "pi", "pin/model")
    assert subject() == "feat: all"
    staged_patch = calls()[0]["stdin"]
    assert "STAGED_TOKEN" in staged_patch and "MODIFIED_TOKEN" in staged_patch
    assert "UNTRACKED_TOKEN" in staged_patch and "BOTH_WORKTREE" in staged_patch
    assert "BOTH_STAGED" not in staged_patch and "gone.org" in staged_patch
    cmds = git_cmds()
    assert cmds.index("add") < cmds.index("commit") < cmds.index("push")
    assert cmds.count("push") == 1
    remote_names = subprocess.run(
        [real_git, "--git-dir", str(bare), "ls-tree", "-r", "--name-only", "HEAD"],
        capture_output=True, text=True, check=True,
    ).stdout.splitlines()
    assert "gone.org" not in remote_names
    for path, content in {
        "staged.org": "STAGED_TOKEN\n",
        "both.org": "BOTH_WORKTREE\n",
        "inbox.org": "* TODO initial\nMODIFIED_TOKEN\n",
        "new.org": "UNTRACKED_TOKEN\n",
    }.items():
        shown = subprocess.run(
            [real_git, "--git-dir", str(bare), "show", f"HEAD:{path}"],
            capture_output=True, text=True, check=True,
        ).stdout
        assert shown == content, path
    assert subprocess.run(
        [real_git, "--git-dir", str(bare), "log", "-1", "--format=%s"],
        capture_output=True, text=True, check=True,
    ).stdout.strip() == "feat: all"

    make_repo()
    dirty("inbox.org", "* TODO initial\nDIRTY\n")
    (repo / "extra.org").write_text("EXTRA\n")
    listed = porcelain()
    before = head()
    result = run(["ship", "--agent-ui"], cwd=repo)
    assert result.returncode == 3, (result.returncode, result.stderr)
    marker, digest = result.stdout.split()
    assert marker == "git-llm-confirm"
    assert result.stderr == listed
    assert calls() == []
    assert_no_git_writes()
    assert head() == before and git("diff", "--cached", "--name-only").stdout == ""
    (repo / "later.org").write_text("LATER\n")
    result = run(["ship", "--confirmed-status", digest], cwd=repo)
    assert result.returncode == 1, (result.returncode, result.stderr)
    assert result.stdout == ""
    assert result.stderr == "The file list changed. Review it again before staging.\n"
    assert calls() == []
    assert "add" not in git_cmds() and "commit" not in git_cmds() and "push" not in git_cmds()
    assert head() == before and git("diff", "--cached", "--name-only").stdout == ""
    assert "later.org" not in git("ls-files").stdout
    assert (repo / "later.org").read_text() == "LATER\n"

    # Host without a local model: Pi message falls back; omp message stays @tiny.
    helper.write_text(commit_src_work)
    make_repo()
    dirty("inbox.org", "* TODO initial\n* TODO buy milk\n")
    result = run(["message"], cwd=repo, expect="buy milk", case="subject")
    assert result.stdout == "docs(org): update daily notes\n"
    assert_model(calls()[0], "omp", "@tiny")
    result = run(["message"], cwd=repo, env_model="mlx/test", expect="buy milk", case="subject")
    assert_model(calls()[0], "omp", "mlx/test")
    result = run(["message", "--stdin", "--agent", "pi"], input="Write\n", fail_first=1, case="body")
    assert result.returncode == 0, result.stderr
    assert result.stdout == "feat: title\n\nbody line\n"
    assert len(calls()) == 2
    assert_model(calls()[0], "pi", "magpie/grok/grok-4.7:low")
    assert_model(calls()[1], "pi", None)
    result = run(["message", "--agent", "pi"], cwd=repo, expect="buy milk", case="subject")
    assert result.stdout == "docs(org): update daily notes\n"
    assert_model(calls()[0], "pi", "magpie/grok/grok-4.7:low")
    result = run(["commit", "--agent", "pi"], cwd=repo)
    assert result.returncode != 0 and "Nothing staged" in result.stderr
    assert calls() == []

    # Configured ${alias} expansion and host-aware candidate lists at runtime.
    helper.write_text(configured_personal_llm)
    result = run(["message", "--stdin", "--agent", "pi"], input="Write\n", fail_first=1, case="body")
    assert result.returncode == 0, result.stderr
    assert len(calls()) == 2
    assert_model(calls()[0], "pi", local_model)
    assert_model(calls()[1], "pi", None)

    helper.write_text(configured_personal_daily)
    result = run(["message", "--stdin", "--agent", "pi"], input="Write\n", fail_first=1, case="body")
    assert result.returncode == 0, result.stderr
    assert len(calls()) == 2
    assert_model(calls()[0], "pi", "magpie/grok/grok-4.7:low")
    assert_model(calls()[1], "pi", None)
    make_repo()
    cfg_bare = tdir / "remote-cfg.git"
    subprocess.run([real_git, "init", "-q", "--bare", "-b", "main", str(cfg_bare)], check=True)
    subprocess.run([real_git, "remote", "add", "origin", str(cfg_bare)], cwd=repo, check=True)
    subprocess.run([real_git, "push", "-q", "-u", "origin", "HEAD"], cwd=repo, check=True)
    stage("one.org", "one\n")
    result = run(["commit", "--agent", "pi"], cwd=repo, reply="feat: pi candidate")
    assert result.returncode == 0, result.stderr
    assert_model(calls()[0], "pi", "magpie/cursor/composer-2.5")
    stage("two.org", "two\n")
    result = run(["ship", "--agent", "pi"], cwd=repo, reply="feat: pi empty")
    assert result.returncode == 0, result.stderr
    assert_model(calls()[0], "pi", None)
    stage("three.org", "three\n")
    result = run(["commit"], cwd=repo)
    assert result.returncode == 0, result.stderr
    assert_model(calls()[0], "omp", "iv-codex/gpt-6-luna:medium")
    result = run(["ship"], cwd=repo)
    assert result.returncode == 0, result.stderr
    assert_model(calls()[0], "omp", "@spark")

    helper.write_text(configured_iv_work)
    result = run(["message", "--stdin", "--agent", "pi"], input="Write\n", case="body")
    assert result.returncode == 0, result.stderr
    assert_model(calls()[0], "pi", "iv/qwen4-35b-a3b")
    result = run(["commit", "--agent", "pi"], cwd=repo, reply="feat: iv candidate")
    assert result.returncode == 0, result.stderr
    assert_model(calls()[0], "pi", "iv-codex/gpt-6-luna:medium")

    helper.write_text(configured_ci)
    result = run(["message", "--stdin", "--agent", "pi"], input="Write\n", fail_first=1)
    assert result.returncode != 0 and result.stdout == ""
    assert len(calls()) == 1
    assert_model(calls()[0], "pi", None)
    stage("four.org", "four\n")
    result = run(["commit", "--agent", "pi"], cwd=repo, reply="feat: ci fallback")
    assert result.returncode == 0, result.stderr
    assert_model(calls()[0], "pi", None)

    # Runtime resolve() still rejects a leading-dash selector coming from ACTION_MODELS.
    helper.write_text(commit_src_work.replace('"@tiny"', '"--push"', 1))
    result = run(["message", "--stdin"], input="Write\n")
    assert result.returncode == 2 and "option" in result.stderr
    assert calls() == []

print("ok llm-local: backend gating, serve resolution, consumers, and HF/Ollama sync")
