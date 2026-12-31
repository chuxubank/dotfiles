#!/usr/bin/env python3
"""Launch wrappers pick a model from the startup directory.

Expected models are the resolved llm.path_models entries, not a copied id.
"""

import atexit
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from _testlib import capture

root = Path(sys.argv[1]).resolve()
zsh = shutil.which("zsh")
assert zsh, "zsh is required"


def run(template, error=None):
    result = capture(root, ["execute-template"], stdin=template, env={"CI": "true"})
    if error:
        assert result.returncode != 0 and error in result.stderr, result.stderr
        return ""
    assert result.returncode == 0, result.stderr
    return result.stdout


def render(tool, overlay=""):
    # Pin provider availability independently of the machine's caches and pass store.
    template = (
        '{{- $ctx := mergeOverwrite (deepCopy .) (dict "host_env" "iv" "tool" ' + json.dumps(tool) + ') -}}'
        '{{- $_ := set $ctx.llm.providers.magpie "base_url" "https://magpie.example" -}}'
        '{{- range $name := list "iv" "magpie" -}}{{- $_ := set (index $ctx.llm.providers $name) "models" false -}}{{- end -}}'
        + overlay + '{{- includeTemplate "llm/path-model-wrapper" $ctx -}}'
    )
    return run(template)


def fail(path_models, message):
    payload = json.dumps(json.dumps(path_models))
    template = (
        '{{- $ctx := deepCopy . -}}'
        '{{- $_ := set $ctx.llm "path_models" (' + payload + " | fromJson) -}}"
        '{{- includeTemplate "llm/path-model-wrapper" (mergeOverwrite $ctx (dict "tool" "pi")) -}}'
    )
    run(template, message)


def zsh_eval(script, body):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "wrapper.zsh"
        path.write_text(script)
        result = subprocess.run([zsh, "-f", "-c", f"source {path}\n{body}"], text=True, capture_output=True)
    assert result.returncode == 0, result.stderr
    return result.stdout


def configured_path_models():
    raw = run(
        '{{- $out := list -}}'
        '{{- range $rule := .llm.path_models -}}'
        '{{- $model := includeTemplate "llm/resolve-model-alias" (dict "model" $rule.model "aliases" $.llm.models) | trim -}}'
        '{{- $out = append $out (dict "paths" $rule.paths "model" $model) -}}'
        '{{- end -}}'
        '{{- $out | toJson -}}'
    )
    rules = json.loads(raw)
    assert rules, "llm.path_models is empty"
    return rules


def model_for(rules, keys):
    matches = [rule["model"] for rule in rules if keys in rule["paths"]]
    assert len(matches) == 1, (keys, rules)
    return matches[0]


def split_qualified(model):
    provider, sep, model_id = model.partition("/")
    assert sep and provider and model_id, model
    return provider, model_id


def goose_provider(provider):
    if provider in {"openai", "anthropic", "ollama", "openrouter"}:
        return provider
    return "custom_chezmoi_" + provider


qualified = "example/model"
fail([{"path": ["workspace", "iv"], "model": qualified}], "paths must be a list of path.toml key lists")
fail([{"paths": ["workspace", "iv"], "model": qualified}], "each paths entry must be a path.toml key list")
fail([{"paths": [["workspace", "missing"]], "model": qualified}], "unknown path workspace.missing")
fail([{"paths": [["chezmoi", "homeDir"]], "model": qualified}], "unknown path chezmoi.homeDir")
fail(
    [
        {"paths": [["workspace", "iv"]], "model": qualified},
        {"paths": [["workspace", "iv"]], "model": qualified},
    ],
    "duplicate prefix",
)
fail([{"paths": [["workspace", "iv"]], "model": "example/${missing_model}"}], "unknown alias")
fail([{"paths": [["workspace", "iv"]], "model": "bare-id"}], "must be alias/id")

pi = render("pi")
omp = render("omp")



for host in ("iv", "personal"):
    template = (
        '{{- $ctx := mergeOverwrite (deepCopy .) (dict "host_env" '
        + json.dumps(host) + ' "tool" "omp") -}}'
        '{{- $_ := set $ctx.llm.providers.magpie "base_url" "https://magpie.example" -}}'
        '{{- range $name := list "iv" "magpie" -}}{{- $_ := set (index $ctx.llm.providers $name) "models" false -}}{{- end -}}'
        '{{- $cfg := includeTemplate "llm/tool-config" (mergeOverwrite (deepCopy $ctx) (dict "profile" "")) | fromJson -}}'
        '{{- $iv := includeTemplate "llm/omp-profile" (mergeOverwrite (deepCopy $ctx) (dict "profile" "iv")) | fromYaml -}}'
        '{{- $personal := includeTemplate "llm/omp-profile" (mergeOverwrite (deepCopy $ctx) (dict "profile" "personal")) | fromYaml -}}'
        '{{- dict "enabled_models" $cfg.enabled_models "iv" $iv "personal" $personal | toJson -}}'
    )
    rendered = json.loads(run(template))
    enabled_models = rendered["enabled_models"]
    iv_overlay = rendered["iv"]
    personal_overlay = rendered["personal"]
    assert any(model.startswith(("iv/", "iv-")) for model in enabled_models), (host, enabled_models)
    assert any(model.startswith("magpie/") for model in enabled_models), (host, enabled_models)
    assert "magpie/gemini-web/gemini-{auto,helium,neon}" in enabled_models, (host, enabled_models)
    assert "magpie/gemini-web/gemini-{auto,helium,neon}" in personal_overlay["enabledModels"], (host, personal_overlay["enabledModels"])
    assert "enabledModels" not in iv_overlay, (host, iv_overlay)
    assert personal_overlay.get("enabledModels"), (host, personal_overlay)
    assert all(not model.startswith(("iv/", "iv-")) for model in personal_overlay["enabledModels"]), (host, personal_overlay)
    assert iv_overlay.get("modelRoles"), (host, iv_overlay)
    assert personal_overlay.get("modelRoles"), (host, personal_overlay)
    iv_roles = [model for role, model in iv_overlay["modelRoles"].items() if role != "judge"]
    personal_roles = list(personal_overlay["modelRoles"].values())
    assert all(split_qualified(model.rsplit(":", 1)[0])[0].startswith(("iv", "mlx")) for model in iv_roles), (host, iv_roles)
    assert all(not split_qualified(model.rsplit(":", 1)[0])[0].startswith("iv") for model in personal_roles), (host, personal_roles)
    assert "spark" not in iv_overlay["modelRoles"], (host, iv_overlay["modelRoles"])
    assert "spark" in personal_overlay["modelRoles"], (host, personal_overlay["modelRoles"])
    judge = personal_overlay["modelRoles"]["judge"]
    assert iv_overlay["modelRoles"]["judge"] == judge, (host, iv_overlay["modelRoles"])
    assert judge in enabled_models and judge in personal_overlay["enabledModels"], judge

# Profile-local settings merge beneath derived roles, agent overrides, and picker.
profile_settings = json.loads(run(
    '{{- $ctx := mergeOverwrite (deepCopy .) (dict "host_env" "iv" "tool" "omp") -}}'
    '{{- $_ := set $ctx.llm.providers.magpie "base_url" "https://magpie.example" -}}'
    '{{- range $name := list "iv" "magpie" -}}{{- $_ := set (index $ctx.llm.providers $name) "models" false -}}{{- end -}}'
    '{{- $_ := set $ctx.llm.tools.omp.profiles.personal "settings" (dict "prewalk" (dict "auto" "off") "task" (dict "maxConcurrency" 1)) -}}'
    '{{- $iv := includeTemplate "llm/omp-profile" (mergeOverwrite (deepCopy $ctx) (dict "profile" "iv")) | fromYaml -}}'
    '{{- $personal := includeTemplate "llm/omp-profile" (mergeOverwrite (deepCopy $ctx) (dict "profile" "personal")) | fromYaml -}}'
    '{{- dict "iv" $iv "personal" $personal | toJson -}}'
))
assert profile_settings["personal"]["prewalk"] == {"auto": "off"}, profile_settings["personal"]
assert profile_settings["personal"]["task"]["maxConcurrency"] == 1, profile_settings["personal"]
assert profile_settings["personal"]["task"].get("agentModelOverrides"), profile_settings["personal"]
assert profile_settings["personal"].get("modelRoles"), profile_settings["personal"]
assert profile_settings["personal"].get("enabledModels"), profile_settings["personal"]
assert "prewalk" not in profile_settings["iv"], profile_settings["iv"]
assert "maxConcurrency" not in profile_settings["iv"].get("task", {}), profile_settings["iv"]

# Spark's model is not in this published list, so the role is omitted.
# The id stays in omp.yaml; do not pin it here.
unavailable = json.loads(run(
    '{{- $ctx := mergeOverwrite (deepCopy .) (dict "host_env" "personal" "tool" "omp") -}}'
    '{{- $_ := set $ctx.llm.providers.magpie "base_url" "https://magpie.example" -}}'
    '{{- $_ := set $ctx.llm.providers.magpie "models" (list "not-the-spark-model") -}}'
    '{{- $personal := includeTemplate "llm/omp-profile" (mergeOverwrite (deepCopy $ctx) (dict "profile" "personal")) | fromYaml -}}'
    '{{- $cfg := includeTemplate "llm/tool-config" (mergeOverwrite (deepCopy $ctx) (dict "profile" "")) | fromJson -}}'
    '{{- dict "personal" (index $personal "modelRoles") "global" $cfg.default_models | toJson -}}'
))
assert "spark" not in unavailable["personal"], unavailable["personal"]
assert "spark" not in unavailable["global"], unavailable["global"]
# A chat-only list must not suppress the separately registered System One judge.
assert unavailable["personal"]["judge"] == unavailable["global"]["judge"], unavailable

# The same candidate, taken from omp.yaml, is selected when the list contains it.
available = json.loads(run(
    '{{- $ctx := mergeOverwrite (deepCopy .) (dict "host_env" "personal" "tool" "omp") -}}'
    '{{- $raw := index (index $ctx.llm.tools.omp.default_models "spark") 0 -}}'
    '{{- $spark := includeTemplate "llm/resolve-model-alias" (dict "model" $raw "aliases" $ctx.llm.models) -}}'
    '{{- $id := join "/" (slice (splitList "/" $spark) 1) -}}'
    '{{- $_ := set $ctx.llm.providers.magpie "base_url" "https://magpie.example" -}}'
    '{{- $_ := set $ctx.llm.providers.magpie "models" (list $id) -}}'
    '{{- $personal := includeTemplate "llm/omp-profile" (mergeOverwrite (deepCopy $ctx) (dict "profile" "personal")) | fromYaml -}}'
    '{{- $cfg := includeTemplate "llm/tool-config" (mergeOverwrite (deepCopy $ctx) (dict "profile" "")) | fromJson -}}'
    '{{- dict "spark" $spark "personal" (index $personal "modelRoles") "global" $cfg.default_models | toJson -}}'
))
assert available["personal"].get("spark") == available["spark"], available
assert available["global"].get("spark") == available["spark"], available

pi_enabled = json.loads(run(
    '{{- $ctx := mergeOverwrite (deepCopy .) (dict "host_env" "personal" "tool" "pi") -}}'
    '{{- $_ := set $ctx.llm.providers.magpie "base_url" "https://magpie.example" -}}'
    '{{- range $name := list "iv" "magpie" -}}{{- $_ := set (index $ctx.llm.providers $name) "models" false -}}{{- end -}}'
    '{{- (includeTemplate "llm/tool-config" $ctx | fromJson).enabled_models | toJson -}}'
))
assert "magpie/gemini-web/gemini-{auto,helium,neon}" in pi_enabled, pi_enabled

rules = configured_path_models()
personal = model_for(rules, ["workspace", "personal"])
iv = model_for(rules, ["workspace", "iv"])
personal_provider, personal_id = split_qualified(personal)
# [chezmoi, workingTree] is the source passed to execute-template, not a
# path.toml location. CI checks out somewhere other than ~/.local/share/chezmoi.
working_tree = os.path.normpath(run("{{- .chezmoi.workingTree -}}").strip())
listing = zsh_eval(
    pi,
    r"""
print -r -- "count=$#PATH_MODEL_PREFIXES"
for (( i = 1; i <= $#PATH_MODEL_PREFIXES; i++ )); do
  print -r -- "$PATH_MODEL_PREFIXES[i] $PATH_MODEL_MODELS[i]"
done
""",
)
rows = dict(line.rsplit(" ", 1) for line in listing.splitlines() if line.startswith("/"))
chezmoi_matches = [prefix for prefix in rows if os.path.normpath(prefix) == working_tree]
assert chezmoi_matches, (working_tree, sorted(rows))
chezmoi_prefix = chezmoi_matches[0]
personal_prefix = next(prefix for prefix in rows if prefix.endswith("/Developer/Personal"))
# Later template renders stat this tree. Create it only for the cwd checks,
# and remove it again when this process made the empty directory.
if not Path(personal_prefix).exists():

    def remove_empty_created_tree() -> None:
        current = Path(personal_prefix)
        home = Path.home()
        while current != home and current.is_dir():
            try:
                current.rmdir()
            except OSError:
                return
            current = current.parent

    atexit.register(remove_empty_created_tree)
oss_prefix = next(prefix for prefix in rows if prefix.endswith("/Developer/OpenSource"))
iv_prefix = next(prefix for prefix in rows if prefix.endswith("/Developer/InfinityValley"))
assert rows[chezmoi_prefix] == personal
assert rows[personal_prefix] == personal
assert rows[oss_prefix] == personal
assert rows[iv_prefix] == iv
profile_selection = zsh_eval(
    omp,
    f"cd {shlex.quote(chezmoi_prefix)}\n" + r'''
show() { unset PI_CONFIG_FILES; path_model_omp_profile "$@"; print -r -- "${PI_CONFIG_FILES:-none}"; }
show
show --cwd /tmp
''' + f"show --cwd {shlex.quote(iv_prefix)}\n" + r'''
show --model explicit/model
''' + f"show --profile iv --cwd {shlex.quote(chezmoi_prefix)}\n"
    + f"show --profile=personal --cwd {shlex.quote(iv_prefix)}\n"
    + r'''show --profile work
show models --profile iv
''',
).splitlines()
assert profile_selection[0].endswith("/.omp/agent/personal-profile.yml"), profile_selection
assert profile_selection[1] == "none", profile_selection
assert profile_selection[2].endswith("/.omp/agent/iv-profile.yml"), profile_selection
assert profile_selection[3] == profile_selection[0], profile_selection
assert profile_selection[4] == profile_selection[2], profile_selection
assert profile_selection[5] == profile_selection[0], profile_selection
assert profile_selection[6] == profile_selection[0], profile_selection
assert profile_selection[7] == profile_selection[0], profile_selection
stripped = zsh_eval(
    omp,
    f"cd {shlex.quote(chezmoi_prefix)}\n" + r'''
run() {
  unset PI_CONFIG_FILES
  path_model_omp_profile "$@"
  path_model_plan "$@"
  if (( $#PLAN_ARGS )); then print -rl -- "${PLAN_ARGS[@]}"; fi
  print -rl -- --- "${PI_CONFIG_FILES:-none}"
  print -r -- '==='
}
run --profile iv --model keep
run models --profile iv
run --profile=personal
run --profile work
run -- --profile iv
run launch --profile iv
run acp --profile=iv
run grep --profile iv
run --api-key --profile=iv
run --provider --profile=iv
run --session --profile iv
run --plan --profile iv
''',
).splitlines()
personal_overlay = profile_selection[0]
iv_overlay = profile_selection[2]
sections = []
current = []
for line in stripped:
    if line == "===":
        sections.append(current)
        current = []
    else:
        current.append(line)
assert sections == [
    ["--model", "keep", "---", iv_overlay],
    ["models", "--profile", "iv", "---", personal_overlay],
    ["---", personal_overlay],
    ["--profile", "work", "---", personal_overlay],
    ["--", "--profile", "iv", "---", personal_overlay],
    ["launch", "---", iv_overlay],
    ["acp", "---", iv_overlay],
    ["grep", "--profile", "iv", "---", personal_overlay],
    ["--api-key", "--profile=iv", "---", personal_overlay],
    ["--provider", "--profile=iv", "---", personal_overlay],
    ["--session", "---", iv_overlay],
    ["--plan", "---", iv_overlay],
], sections
help_after = zsh_eval(
    omp,
    r'''
gate() {
  if path_model_omp_should_passthrough "$@"; then
    print -r -- pass
  else
    print -r -- plan
  fi
  if (( $#PATH_MODEL_OMP_ARGS )); then print -rl -- "${PATH_MODEL_OMP_ARGS[@]}"; fi
  print -r -- '==='
}
gate help
gate --profile iv help
gate --profile work help
''',
).splitlines()
help_sections = []
help_current = []
for line in help_after:
    if line == "===":
        help_sections.append(help_current)
        help_current = []
    else:
        help_current.append(line)
assert help_sections == [
    ["pass", "help"],
    ["pass", "help"],
    ["plan", "--profile", "work", "help"],
], help_sections
chosen = zsh_eval(
    pi,
    "show() { local found; found=$(path_model_for \"$1\"); print -r -- \"[$found]\"; }\n"
    + f"""
show {json.dumps(chezmoi_prefix + "/home")}
show {json.dumps(personal_prefix + "/blog")}
show {json.dumps(personal_prefix + "ity/blog")}
show {json.dumps(oss_prefix + "/luvus")}
show {json.dumps(iv_prefix + "/ivc")}
show /tmp
""",
).splitlines()
assert chosen == [f"[{personal}]", f"[{personal}]", "[]", f"[{personal}]", f"[{iv}]", "[]"]

skip = zsh_eval(
    omp,
    r"""
check() { path_model_skip "$@"; print -r -- "$? $REPLY"; }
check
check --model other/model
check --continue
check -r abc123
check plugin list
check acp
check --cwd /tmp/work 'fix the bug'
check -- 'plugin should stay a message'
""",
)
assert skip.splitlines() == [
    "1 ",
    "0 ",
    "0 ",
    "0 ",
    "0 ",
    "1 ",
    "1 /tmp/work",
    "1 ",
]

pi_skip = zsh_eval(
    pi,
    r"""
path_model_skip install pkg; print -r -- $?
path_model_skip 'fix the bug'; print -r -- "$? $REPLY"
path_model_skip --provider example; print -r -- $?
""",
)
assert pi_skip.splitlines() == ["0", "1 ", "0"]

pi_bin_template = (root / "home/bin/executable_pi.tmpl").read_text()
pi_bin = run(
    '{{- $ctx := mergeOverwrite (deepCopy .) (dict "host_env" "iv") -}}'
    '{{- $_ := set $ctx.llm.providers.magpie "base_url" "https://magpie.example" -}}'
    '{{- range $name := list "iv" "magpie" -}}{{- $_ := set (index $ctx.llm.providers $name) "models" false -}}{{- end -}}'
    '{{- with $ctx -}}' + pi_bin_template + '{{- end -}}'
)
pi_defaults = zsh_eval(
    pi_bin,
    "cd " + json.dumps(chezmoi_prefix) + r"""
plan() { path_model_plan "$@"; path_model_apply_defaults; print -rl -- "---" "$PLAN_SKIP" "${PLAN_ARGS[@]}"; }
plan
plan 'fix the bug'
plan --continue
plan --model other/model
plan --session-control
plan --no-session-control
plan install pkg
plan --help
plan -p 'one shot'
plan --mode json 'one shot'
plan --mode=rpc
plan --delete
""",
)
assert pi_defaults.splitlines() == [
    "---", "0", "--session-control", "--model", personal,
    "---", "0", "--session-control", "--model", personal, "fix the bug",
    "---", "1", "--session-control", "--continue",
    "---", "1", "--session-control", "--model", "other/model",
    "---", "0", "--model", personal, "--session-control",
    "---", "0", "--model", personal, "--no-session-control",
    "---", "1", "install", "pkg",
    "---", "1", "--help",
    "---", "0", "--model", personal, "-p", "one shot",
    "---", "0", "--model", personal, "--mode", "json", "one shot",
    "---", "0", "--model", personal, "--mode=rpc",
    "---", "0", "--model", personal, "--delete",
]

pi_no_mitsupi = run(
    '{{- $ctx := mergeOverwrite (deepCopy .) (dict "host_env" "iv") -}}'
    '{{- $_ := set $ctx.llm.providers.magpie "base_url" "https://magpie.example" -}}'
    '{{- range $name := list "iv" "magpie" -}}{{- $_ := set (index $ctx.llm.providers $name) "models" false -}}{{- end -}}'
    '{{- range $p := $ctx.plugins.pi.providers -}}{{- if eq $p.name "mitsupi" -}}{{- $_ := set $p "when" (dict "enabled" false) -}}{{- end -}}{{- end -}}'
    '{{- with $ctx -}}' + pi_bin_template + '{{- end -}}'
)
assert zsh_eval(
    pi_no_mitsupi,
    "cd /tmp\npath_model_plan 'hi'\npath_model_apply_defaults\nprint -rl -- \"${PLAN_ARGS[@]}\"\n",
).splitlines() == ["hi"]

opencode = render("opencode")
grok_api = render("grok-api")
agy_api = render("agy-api")
goose = render("goose")
copilot = render("copilot")

copilot_plan = zsh_eval(
    copilot,
    "mkdir -p " + json.dumps(personal_prefix) + "\ncd " + json.dumps(personal_prefix) + r"""
path_model_plan
print -r -- "$PLAN_SKIP"
print -l -- "${PLAN_ARGS[@]}"
if [[ -n $PATH_MODEL_COPILOT_ALIAS ]]; then
  print -r -- "$PATH_MODEL_COPILOT_URL[$PATH_MODEL_COPILOT_ALIAS]"
  print -r -- "$PATH_MODEL_COPILOT_AUTH[$PATH_MODEL_COPILOT_ALIAS]"
fi
""",
)
copilot_lines = copilot_plan.splitlines()
if f"PATH_MODEL_COPILOT_URL[{personal_provider}]" in copilot:
    assert copilot_lines[:3] == ["0", "--model", personal_id]
    assert copilot_lines[3].startswith("https://")
    assert "pass-field" in copilot_lines[4] and "gateway-key" in copilot_lines[4]
else:
    assert copilot_lines == ["0", ""]

opencode_skip = zsh_eval(
    opencode,
    r"""
check() { path_model_skip "$@"; print -r -- "$? $REPLY"; }
check
check /tmp/work
check models
check acp
check future-subcommand
check -p run
check --completions zsh
check run -m other/model
check run 'fix src/main.go'
check mini
check --server http://127.0.0.1:9 run hi
check run --fork
check mini --continue
check run --help
""",
)
assert opencode_skip.splitlines() == [
    "0 ",
    "0 ",
    "0 ",
    "0 ",
    "0 ",
    "0 ",
    "0 ",
    "0 ",
    "1 ",
    "1 ",
    "1 ",
    "0 ",
    "0 ",
    "0 ",
]

opencode_plan = zsh_eval(
    opencode,
    "cd " + json.dumps(chezmoi_prefix) + r"""
plan() { path_model_plan "$@"; path_model_apply_defaults; print -rl -- "---" "$PLAN_SKIP" "${PLAN_ARGS[@]}"; }
plan
plan /tmp/work
plan -p run
plan --completions zsh
plan models
plan acp
plan future-subcommand
plan run 'fix src/main.go'
plan mini
plan --log-level error run hi
plan run --model other/model x
plan run --yolo x
plan run --dangerously-skip-permissions x
plan run --help
plan mini --fork
""",
)
assert opencode_plan.splitlines() == [
    "---",
    "1",
    "---",
    "1",
    "/tmp/work",
    "---",
    "1",
    "-p",
    "run",
    "---",
    "1",
    "--completions",
    "zsh",
    "---",
    "1",
    "models",
    "---",
    "1",
    "acp",
    "---",
    "1",
    "future-subcommand",
    "---",
    "0",
    "run",
    "--auto",
    "--model",
    personal,
    "fix src/main.go",
    "---",
    "0",
    "mini",
    "--model",
    personal,
    "---",
    "0",
    "--log-level",
    "error",
    "run",
    "--auto",
    "--model",
    personal,
    "hi",
    "---",
    "1",
    "run",
    "--auto",
    "--model",
    "other/model",
    "x",
    "---",
    "0",
    "run",
    "--model",
    personal,
    "--yolo",
    "x",
    "---",
    "0",
    "run",
    "--model",
    personal,
    "--dangerously-skip-permissions",
    "x",
    "---",
    "1",
    "run",
    "--help",
    "---",
    "1",
    "mini",
    "--fork",
]

grok_skip = zsh_eval(
    grok_api,
    r"""
path_model_skip --cwd /tmp/work; print -r -- "$? $REPLY"
path_model_skip plugin; print -r -- $?
path_model_skip agent 'do it'; print -r -- "$? $REPLY"
""",
)
assert grok_skip.splitlines() == ["1 /tmp/work", "0", "1 "]

grok_native = run((root / "home/bin/executable_grok.tmpl").read_text())
grok_native_out = zsh_eval(
    grok_native,
    r"""
GROK_ARGS=(agent 'do it'); grok_apply_bypass; print -l -- "${GROK_ARGS[@]}"
print -r -- "---"
GROK_ARGS=(--permission-mode plan 'do it'); grok_apply_bypass; print -l -- "${GROK_ARGS[@]}"
""",
)
assert grok_native_out.splitlines() == [
    "--permission-mode", "bypassPermissions", "agent", "do it",
    "---",
    "--permission-mode", "plan", "do it",
]

codex_native = run((root / "home/bin/executable_codex.tmpl").read_text())
codex_native_out = zsh_eval(
    codex_native,
    r"""
CODEX_ARGS=(exec 'do it'); codex_apply_bypass; print -l -- "${CODEX_ARGS[@]}"
print -r -- "---"
CODEX_ARGS=(--yolo exec 'do it'); codex_apply_bypass; print -l -- "${CODEX_ARGS[@]}"
""",
)
assert codex_native_out.splitlines() == [
    "--yolo", "exec", "do it",
    "---",
    "--yolo", "exec", "do it",
]

agy_native = run((root / "home/bin/executable_agy.tmpl").read_text())
agy_native_out = zsh_eval(
    agy_native,
    r"""
AGY_ARGS=(-p 'do it'); agy_apply_bypass; print -l -- "${AGY_ARGS[@]}"
print -r -- "---"
AGY_ARGS=(--dangerously-skip-permissions -p 'do it'); agy_apply_bypass; print -l -- "${AGY_ARGS[@]}"
""",
)
assert agy_native_out.splitlines() == [
    "--dangerously-skip-permissions", "-p", "do it",
    "---",
    "--dangerously-skip-permissions", "-p", "do it",
]

agy_skip = zsh_eval(
    agy_api,
    r"""
path_model_skip; print -r -- $?
path_model_skip -p models; print -r -- $?
path_model_skip models; print -r -- $?
path_model_skip acp; print -r -- $?
path_model_skip --model other; print -r -- $?
path_model_skip -c; print -r -- $?
""",
)
assert agy_skip.splitlines() == ["1", "1", "0", "0", "0", "0"]

agy_plan = zsh_eval(
    agy_api,
    "mkdir -p " + json.dumps(personal_prefix) + "\ncd " + json.dumps(personal_prefix) + r"""
path_model_plan -p 'fix the bug'
path_model_apply_defaults
print -r -- "$PLAN_SKIP"
print -l -- "${PLAN_ARGS[@]}"
print -r -- "---"
path_model_plan models
path_model_apply_defaults
print -r -- "$PLAN_SKIP"
print -l -- "${PLAN_ARGS[@]}"
print -r -- "---"
AGY_API_PROVIDER=google path_model_plan models
AGY_API_PROVIDER=google path_model_apply_defaults
print -r -- "$PLAN_SKIP"
print -l -- "${PLAN_ARGS[@]}"
print -r -- "---"
path_model_plan --help
path_model_apply_defaults
print -r -- "$PLAN_SKIP"
print -l -- "${PLAN_ARGS[@]}"
print -r -- "---"
cd /tmp
path_model_plan -p 'elsewhere'
print -r -- "$PLAN_SKIP"
print -l -- "${PLAN_ARGS[@]}"
print -r -- "---"
path_model_for() { path_model_pick """ + shlex.quote(iv_prefix) + r"""; }
path_model_plan -p 'iv dir'
print -r -- "$PLAN_SKIP"
print -l -- "${PLAN_ARGS[@]}"
""",
)
agy_default = zsh_eval(agy_api, "print -r -- $PATH_MODEL_DEFAULT\n").strip()
agy_default_provider, agy_default_id = split_qualified(agy_default)
agy_settings_dir = zsh_eval(agy_api, "print -r -- $PATH_MODEL_AGY_SETTINGS_DIR\n").strip()
assert agy_settings_dir.endswith("/.gemini/config/settings"), agy_settings_dir
assert agy_plan.splitlines() == [
    "0", "--dangerously-skip-permissions", "--settings", f"{agy_settings_dir}/{personal_provider}.json",
    "--model", personal_id, "-p", "fix the bug",
    "---",
    "1", "--dangerously-skip-permissions", "--settings", f"{agy_settings_dir}/{agy_default_provider}.json", "models",
    "---",
    "1", "--dangerously-skip-permissions", "--settings", f"{agy_settings_dir}/google.json", "models",
    "---",
    "1", "--dangerously-skip-permissions", "--help",
    "---",
    "0", "--model", agy_default_id, "-p", "elsewhere",
    "---",
    "0", "--model", agy_default_id, "-p", "iv dir",
]

agy_live_cfg = json.loads(run(
    '{{- includeTemplate "llm/tool-config" (merge (dict "tool" "agy-api" "withPathModels" true) .) -}}'
))
agy_settings_root = root / "home/dot_gemini/config/settings"
agy_missing = [
    alias for alias in agy_live_cfg["providers"]
    if not (agy_settings_root / f"{alias}.json.tmpl").is_file()
]
assert not agy_missing, agy_missing

agy_off = render(
    "agy-api",
    '{{- $_ := set $ctx.llm.providers.magpie "base_url" "" -}}{{- $_ := set $ctx.llm.providers.google "base_url" "" -}}',
)
agy_off_out = zsh_eval(
    agy_off,
    r"""
path_model_agy_export --help; print -r -- "help=$?"
path_model_agy_export -p hi 2>/dev/null; print -r -- "run=$?"
""",
)
assert agy_off_out.splitlines() == ["help=0", "run=1"]

goose_plan = zsh_eval(
    goose,
    "mkdir -p " + json.dumps(personal_prefix) + "\ncd " + json.dumps(personal_prefix) + r"""
path_model_plan session 'fix the bug'
print -r -- "$PLAN_SKIP"
print -l -- "${PLAN_ARGS[@]}"
print -r -- "---"
path_model_plan session list
print -r -- "$PLAN_SKIP"
print -l -- "${PLAN_ARGS[@]}"
print -r -- "---"
path_model_plan update
print -r -- "$PLAN_SKIP"
""",
)
grok_plan = zsh_eval(
    grok_api,
    'cd /tmp\npath_model_plan\nprint -l -- "${PLAN_ARGS[@]}"\n'
    'print -r -- "---"\n'
    f'path_model_for() {{ print -r -- {json.dumps(iv)}; }}\n'
    'path_model_plan\nprint -l -- "${PLAN_ARGS[@]}"\n',
)
grok_default = zsh_eval(grok_api, "print -r -- $PATH_MODEL_DEFAULT\n").strip()
assert grok_plan.splitlines() == ["--model", grok_default, "---", "--model", iv]

codex_api = render("codex-api")
codex_default = zsh_eval(codex_api, "print -r -- $PATH_MODEL_DEFAULT\n").strip()
codex_default_provider, codex_default_id = split_qualified(codex_default)
codex_plan = zsh_eval(
    codex_api,
    "mkdir -p " + json.dumps(personal_prefix) + "\ncd " + json.dumps(personal_prefix) + r"""
path_model_plan 'fix the bug'
print -r -- "$PLAN_SKIP"
print -l -- "${PLAN_ARGS[@]}"
print -r -- "---"
path_model_plan exec resume last
print -r -- "$PLAN_SKIP"
print -r -- "---"
path_model_plan --model other
print -r -- "$PLAN_SKIP"
print -r -- "---"
path_model_plan -C /tmp exec elsewhere
print -r -- "$PLAN_SKIP"
print -l -- "${PLAN_ARGS[@]}"
print -r -- "---"
path_model_plan app
print -r -- "$PLAN_SKIP"
""",
)
codex_lines = codex_plan.splitlines()
separator = codex_lines.index("---")
launch, rest = codex_lines[:separator], codex_lines[separator + 1 :]
catalog_dir = zsh_eval(
    codex_api,
    "print -r -- $PATH_MODEL_CODEX_CATALOG_DIR\n",
).strip()
assert rest == [
    "1", "---", "1", "---", "0",
    "-c", f'model_provider="{codex_default_provider}"',
    "-c", f'model="{codex_default_id}"',
    "-c", f'model_catalog_json="{catalog_dir}/{codex_default_provider}.json"',
    "-C", "/tmp", "exec", "elsewhere",
    "---", "1",
]
assert launch == [
    "0", "-c", f'model_provider="{personal_provider}"', "-c", f'model="{personal_id}"',
    "-c", f'model_catalog_json="{catalog_dir}/{personal_provider}.json"',
    "fix the bug",
]
iv_provider, iv_id = split_qualified(iv)
same_provider = zsh_eval(
    codex_api,
    f'path_model_for() {{ print -r -- {json.dumps(iv)}; }}\n'
    'path_model_plan\nprint -l -- "${PLAN_ARGS[@]}"\n',
).splitlines()
assert same_provider == [
    "-c", f'model_provider="{iv_provider}"', "-c", f'model="{iv_id}"',
    "-c", f'model_catalog_json="{catalog_dir}/{iv_provider}.json"',
]
live_cfg = json.loads(run(
    '{{- includeTemplate "llm/tool-config" (merge (dict "tool" "codex-api" "withPathModels" true) .) -}}'
))
live_catalog = json.loads(run('{{ includeTemplate "llm/codex-model-catalog" . }}'))
assert live_catalog["models"] == []
catalog_root = root / "home/dot_codex/model-catalogs"
missing = [
    alias for alias in live_cfg["providers"]
    if not (catalog_root / f"{alias}.json.tmpl").is_file()
]
assert not missing, missing
yolo = zsh_eval(
    codex_api,
    r"""
PLAN_ARGS=(exec resume last)
path_model_bypass
print -l -- "${PLAN_ARGS[@]}"
print -r -- "---"
PLAN_ARGS=(--yolo login)
path_model_bypass
print -l -- "${PLAN_ARGS[@]}"
print -r -- "---"
PLAN_ARGS=(-- --yolo)
path_model_bypass
print -l -- "${PLAN_ARGS[@]}"
""",
)
assert yolo.splitlines() == [
    "--yolo",
    "exec",
    "resume",
    "last",
    "---",
    "--yolo",
    "login",
    "---",
    "--yolo",
    "--",
    "--yolo",
]


def bypass(tool, args):
    body = "PLAN_ARGS=(" + " ".join(json.dumps(arg) for arg in args) + ")\n"
    body += 'path_model_bypass\nif (( $#PLAN_ARGS )); then print -rl -- "${PLAN_ARGS[@]}"; fi\n'
    return zsh_eval(render(tool), body).splitlines()


assert bypass("omp", ["launch"])[:1] == ["--approval-mode=yolo"]
assert bypass("omp", ["--auto-approve", "launch"]) == ["--auto-approve", "launch"]
omp_help = zsh_eval(
    render("omp"),
    'path_model_omp_passthrough help; print $?\n'
    'path_model_omp_passthrough --help; print $?\n'
    'path_model_omp_passthrough launch; print $?\n',
)
assert omp_help.splitlines() == ["0", "1", "1"]
assert bypass("opencode", ["run", "x"]) == ["run", "--auto", "x"]
assert bypass("opencode", []) == []
assert bypass("opencode", ["models"]) == ["models"]
assert bypass("opencode", ["mini"]) == ["mini"]
assert bypass("opencode", ["run", "--yolo", "x"]) == ["run", "--yolo", "x"]
assert bypass("opencode", ["run", "--help"]) == ["run", "--help"]
assert bypass("grok-api", ["agent"])[:2] == ["--permission-mode", "bypassPermissions"]
assert bypass("grok-api", ["--permission-mode", "plan"]) == ["--permission-mode", "plan"]
assert bypass("agy-api", ["-p", "hi"])[:1] == ["--dangerously-skip-permissions"]
assert bypass("agy-api", ["--mode", "plan"]) == ["--mode", "plan"]
assert bypass("copilot", []) == ["--yolo"]
assert bypass("pi", ["hi"]) == ["hi"]
goose_mode = zsh_eval(
    render("goose"),
    'unset GOOSE_MODE\npath_model_apply_defaults\nprint -r -- "$GOOSE_MODE"\n'
    'GOOSE_MODE=ask\npath_model_apply_defaults\nprint -r -- "$GOOSE_MODE"\n',
)
assert goose_mode.splitlines() == ["auto", "ask"]

assert goose_plan.splitlines() == [
    "0",
    "session",
    "--provider",
    goose_provider(personal_provider),
    "--model",
    personal_id,
    "fix the bug",
    "---",
    "1",
    "session",
    "list",
    "---",
    "1",
]

amp = render("amp")
for args, skip in [
    ([], False),
    (["fix the bug"], False),
    (["-x", "login"], False),
    (["--title", "config", "-x", "fix the bug"], False),
    (["login"], True),
    (["threads", "continue"], True),
    (["--model", "other/model"], True),
    (["--mode", "high"], True),
]:
    plan = zsh_eval(
        amp,
        f"cd {shlex.quote(chezmoi_prefix)}\npath_model_plan {shlex.join(args)}\n"
        'print -rl -- "$PLAN_SKIP" "${PLAN_ARGS[@]}"',
    ).splitlines()
    expected = ["1", *args] if skip else ["0", "--model", personal_id, *args]
    assert plan == expected, (args, plan)

amp_iv = zsh_eval(
    amp,
    f'path_model_for() {{ path_model_pick {shlex.quote(iv_prefix)}; }}\n'
    'path_model_plan\nprint -rl -- "$PLAN_SKIP" "${PLAN_ARGS[@]}"',
)
assert amp_iv.splitlines() == ["0"]
assert bypass("amp", ["hi"]) == ["hi"]

# Compare an unsupported rule with a launch outside all prefixes. Copilot,
# grok-api, codex-api, and agy-api still select their own defaults. Goose needs
# a session subcommand.
for tool in ("pi", "omp", "opencode", "grok-api", "agy-api", "goose", "copilot", "codex-api", "amp", "freehand"):
    wrapper = render(tool, """
        {{- $_ := set $ctx.llm.providers.magpie "models" (list "vendor/default") -}}
        {{- $_ := set (index $ctx.llm.tools "copilot") "model" (list "magpie/vendor/default") -}}
        {{- $_ := set (index $ctx.llm.tools "grok-api") "model" (list "magpie/vendor/default") -}}
        {{- $_ := set (index $ctx.llm.tools "codex-api") "model" (list "magpie/vendor/default") -}}
        {{- $_ := set (index $ctx.llm.tools "agy-api") "model" (list "magpie/vendor/default") -}}
        {{- $_ := set $ctx.llm "path_models" (list
          (dict "paths" (list (list "chezmoi" "workingTree")) "model" "magpie/vendor/missing")
          (dict "paths" (list (list "workspace" "iv")) "model" "unknown/vendor/default")) -}}
    """)
    launch = "session prompt" if tool == "goose" else "run prompt" if tool == "opencode" else "prompt"
    if tool in {"copilot", "agy-api"}:
        expected = ["--model", "vendor/default", "prompt"]
    elif tool == "grok-api":
        expected = ["--model", "magpie/vendor/default", "prompt"]
    elif tool == "codex-api":
        expected = [
            "-c", 'model_provider="magpie"',
            "-c", 'model="vendor/default"',
            "-c", f'model_catalog_json="{catalog_dir}/magpie.json"',
            "prompt",
        ]
    else:
        expected = launch.split()
    for directory in (chezmoi_prefix, iv_prefix, "/tmp"):
        args = zsh_eval(
            wrapper,
            f'path_model_for() {{ path_model_pick {shlex.quote(directory)}; }}\n'
            f'path_model_plan {launch}\n' 'print -rl -- "${PLAN_ARGS[@]}"',
        ).splitlines()
        assert args == expected, (tool, directory, args)

freehand = render("freehand")
assert "/.local/bin/freehand" in freehand
names = sorted(set(re.findall(r"PATH_MODEL_FREEHAND_BASE\[([^\]]+)\]=", freehand)))
assert names, "freehand wrapper emitted no connections"
chosen = names[0].strip('"')
planned = zsh_eval(
    freehand,
    "path_model_for() { print -r -- " + json.dumps(chosen + "/vendor/model") + " }\n"
    "path_model_plan 'fix the bug'\n"
    'print -l -- "${PLAN_ARGS[@]}"\n',
).splitlines()
assert planned[0] == "--provider"
assert planned[1] in {"openai-chat", "openai-responses", "anthropic"}
assert planned[2:7] == ["--api-base", planned[3], "--api-key-env", planned[5], "--model"]
assert planned[3].startswith("http")
assert planned[5].startswith("FREEHAND_KEY_")
assert planned[7:] == ["vendor/model", "fix the bug"]
skipped = zsh_eval(
    freehand,
    r"""
path_model_skip login; print -r -- $?
path_model_skip acp; print -r -- $?
path_model_skip --api-base https://example.test; print -r -- $?
path_model_skip 'fix the bug'; print -r -- $?
""",
)
assert skipped.splitlines() == ["0", "1", "0", "1"]
connections = json.loads(run(
    '{{- $ctx := mergeOverwrite (deepCopy .) (dict "host_env" "iv") -}}'
    '{{- $_ := set $ctx.llm.providers.magpie "base_url" "https://magpie.example" -}}'
    '{{- range $name := list "iv" "magpie" -}}{{- $_ := set (index $ctx.llm.providers $name) "models" false -}}{{- end -}}'
    '{{- includeTemplate "llm/freehand-connections" $ctx -}}'
))
assert connections["active"] in connections["connections"]
active = connections["connections"][connections["active"]]
assert active["model"] == connections["model"] and active["model"]
assert active["provider"] in {"openai-chat", "openai-responses", "anthropic"}
assert active["api_key_env"].startswith("FREEHAND_KEY_")
assert active["auth_path"]
