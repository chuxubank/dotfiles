#!/usr/bin/env python3
"""Verify .github/ci-apply-targets.toml declarations and scripts/ci/detect-changes.py."""

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

root = Path(sys.argv[1]).resolve()
script_path = root / "scripts/ci/detect-changes.py"
spec = importlib.util.spec_from_file_location("ci_detect_changes", script_path)
assert spec and spec.loader
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

config = mod.load_config(root / ".github/ci-apply-targets.toml")
declared = set(config["targets"].keys())
rules = config["rules"]
assert set(rules["default_home"]) <= declared, "unknown target in rules.default_home"
assert set(rules["targets"].keys()) <= declared, "unknown target in rules.targets"


def classify(files):
    return mod.select_targets(files, config)


assert classify(None) == ["linux", "macos", "windows"]
assert classify(["README.org", "docs/adr/0001-example.md", "CHANGELOG.md"]) == []
assert classify(["scripts/verify.sh", "schemas/tools.schema.json", "Makefile"]) == []
assert classify(["home/.chezmoiscripts/darwin/run_onchange_after_210_defaults.sh.tmpl"]) == []
assert classify(["home/.chezmoiexternals/darwin.toml.tmpl"]) == []
assert classify(["home/Applications/.chezmoiexternal.toml.tmpl"]) == []
assert classify(["home/private_Library/Fonts/.chezmoiexternal.toml.tmpl"]) == []
assert classify(["home/.chezmoiexternal.toml.tmpl"]) == []

assert classify(
    [
        "home/bin/executable_chezmoi-script",
        "home/dot_oh-my-zsh/custom/completions/_chezmoi-script",
    ]
) == ["linux", "windows"]
assert classify(["home/dot_config/emacs-plus/build.yml"]) == ["macos"]
assert classify(["home/.chezmoidata/packages/brew/casks.toml"]) == ["macos"]
assert classify(["home/executable_dot_sleep.tmpl"]) == ["macos"]
assert classify(["home/AppData/Local/clink/init.lua"]) == ["windows"]
assert classify(["home/Documents/PowerShell/Microsoft.PowerShell_profile.ps1.tmpl"]) == ["windows"]
assert classify(["home/dot_config/infat/config.toml", "home/AppData/y"]) == ["macos", "windows"]
assert classify(["home/.chezmoidata/vicinae.yaml"]) == ["linux", "macos"]
assert classify(["home/dot_config/private_vicinae/modify_settings.json"]) == ["linux", "macos"]
assert classify(["home/dot_local/share/scripts/executable_phoneshot"]) == ["linux", "macos"]
assert classify(["home/dot_local/share/private_vicinae/scripts/executable_toggle-system-appearance"]) == ["linux", "macos"]

for shared in (
    ".github/workflows/ci.yaml",
    ".github/ci-apply-targets.toml",
    "scripts/ci/detect-changes.py",
    "install.sh",
    "home/.chezmoi.toml.tmpl",
    "home/.chezmoiignore",
    "home/.chezmoiremove",
    "home/.chezmoidata/llm/common.yaml",
    "home/.chezmoitemplates/host/facts",
):
    assert classify([shared]) == ["linux", "macos", "windows"], shared

with tempfile.NamedTemporaryFile("r+", encoding="utf-8") as out:
    env = os.environ.copy()
    env.update(
        {
            "EVENT_NAME": "pull_request",
            "GITHUB_OUTPUT": out.name,
            "REPO": "example/repo",
            "BEFORE": "",
            "AFTER": "",
        }
    )
    subprocess.run([sys.executable, str(script_path)], env=env, check=True, capture_output=True)
    out.seek(0)
    kv = dict(line.strip().split("=", 1) for line in out)
    assert kv["has_matrix"] == "true"
    assert [t["name"] for t in json.loads(kv["matrix"])["include"]] == [
        "Linux",
        "macOS",
        "Windows",
    ]

print("ok CI apply target rules")
