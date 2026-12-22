#!/usr/bin/env python3
"""Verify declarative local LLM backends, packages/services/providers gating, and sync scripts."""

import ast
import json
import subprocess
import sys
import tempfile
from pathlib import Path

from _testlib import context_overlay, render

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
    return json.loads(render(root, overlay + expr, env=offline))


# 1. Live llm/local.yaml: only rapid-mlx has a declared model -> only rapid-mlx is active.
resolved_llm = eval_template('{{ includeTemplate "llm/local-resolve" $ctx }}')
assert resolved_llm["backends"]["rapid-mlx"]["enabled"] is True
assert resolved_llm["backends"]["rapid-mlx"]["serve"]["model"] == "LiquidAI/LFM3-1.7B-MLX-4bit"
assert "handy-computer/*" in resolved_llm["hf_external"]
for inactive in ("mlx-lm", "mlx-vlm", "ollama", "llama-cpp"):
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
assert "llama.cpp" not in brew_names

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
assert "llama" not in gptel_live["providers"]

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

print("ok llm-local: backend gating, serve resolution, and HF/Ollama sync")
