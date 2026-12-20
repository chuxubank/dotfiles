#!/usr/bin/env python3
"""Check skills reconciliation and the update shortcut without touching live installs."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from _testlib import capture, context_overlay
from _testlib import render as render_template

root = Path(sys.argv[1]).resolve()

providers = [
    {"name": "direct", "source": "fixture/direct"},
    {
        "name": "nested",
        "source": "fixture/repo/plugins/deep/skills",
        "full_depth": True,
    },
    {"name": ["*", "category-*", "category-a"], "source": "fixture/repo/categories"},
    {"name": "download", "source": "https://fixture.invalid/SKILL.md"},
    {"name": "*", "except": ["tdd"], "source": "fixture/pstack"},
]
fixture_prefix = (
    '{{- $_ := set . "skills" (dict "agents" (list "fixture-agent") '
    '"provider_groups" (dict "test" ('
    + json.dumps(json.dumps(providers))
    + " | fromJson))) -}}"
    '{{- $_ := set .tools "fixture-owner" (dict) -}}'
)


def render(source, prefix=fixture_prefix):
    return render_template(root, source, prefix=prefix)


setup_template = (
    root / "home/.chezmoiscripts/run_onchange_after_200_setup-skills.sh.tmpl"
).read_text()
setup = render(setup_template)
assert "\nskills() {" not in setup


def render_windows():
    stub_dir = Path(tempfile.mkdtemp())
    powershell = stub_dir / "powershell.exe"
    powershell.write_text("#!/bin/sh\nprintf '%s\n' '2026 W47'\n")
    powershell.chmod(0o755)
    result = capture(
        root,
        ["execute-template"],
        stdin='{{- $_ := set .chezmoi "os" "windows" -}}' + setup_template,
        env={"PATH": str(stub_dir) + os.pathsep + os.environ.get("PATH", "")},
    )
    shutil.rmtree(stub_dir)
    if result.returncode != 0:
        raise AssertionError(result.stderr)
    return result.stdout


windows_setup = render_windows()
assert "\nskills() {" in windows_setup
assert "skills/bin/cli.mjs" in windows_setup
subprocess.run([shutil.which("zsh"), "-n"], input=windows_setup, text=True, check=True)
zshrc = render((root / "home/dot_zshrc.tmpl").read_text())
# Execute only this alias, never the rest of the user's shell initialization.
shortcut = next(
    (line for line in zshrc.splitlines() if line.startswith("alias ups=")), None
)
assert shortcut, (
    "ups must delegate update selection to the CLI rather than parsing its private lock"
)

with tempfile.TemporaryDirectory() as tmp:
    sandbox = Path(tmp)
    bins = sandbox / render("{{ .path.tool.bun }}").strip() / "bin"
    bins.mkdir(parents=True)
    for name in ("jq", "mktemp", "rm", "mv", "cat", "sed", "mkdir", "node", "uname"):
        found = shutil.which(name)
        if found:
            (bins / name).symlink_to(found)
    stub = bins / "skills"
    stub.write_text(
        """#!/usr/bin/env python3
import json
import os
import sys

args = sys.argv[1:]
with open(os.environ["MOCK_LOG"], "a") as log:
    log.write(json.dumps(args) + "\\n")
names = ["direct", "nested", "category-a", "category-b", "download", "alpha", "external", "undeclared"]
mode = os.environ.get("MOCK_MODE", "ok")
if args[0] == "list":
    if mode == "inventory-failure":
        sys.exit(8)
    if mode in ("missing", "install-failure"):
        names.remove("nested")
    if mode == "missing-category":
        names.remove("category-b")
    if mode == "missing-alpha":
        names.remove("alpha")
    if mode == "invalid-agent" and "--agent" in args:
        print("{}")
    else:
        entries = [{"path": "/fixture/" + name} for name in names] + [{"path": None}]
        if mode == "rex":
            entries.append({"path": "/fixture/rex", "sourceType": "local"})
        if mode.startswith("xcode"):
            for name in ("apple-current", "apple-retired"):
                entries.append({"path": "/fixture/" + name, "sourceType": "local",
                                "sourceUrl": "/Users/fixture/Library/Developer/Xcode/CodingAssistant/ExportedPlugins/old/codex/skills"})
        print(json.dumps(entries))
elif args[0] == "add" and "--list" in args:
    if mode == "resolve-failure":
        sys.exit(9)
    if "fixture/pstack" in args:
        if mode != "all-excluded":
            print("│    alpha")
        print("│    tdd")
    else:
        print("│    category-a\\n│    category-b")
elif args[0] == "add":
    if mode in ("install-failure", "xcode-add-failure"):
        sys.exit(10)
    if "--json" in args:
        entries = [{"status": "installed", "path": "/fixture/" + name}
                   for name in (["rex"] if mode == "rex" else ["apple-current", "apple-new"])]
        if mode == "xcode-partial":
            entries[-1] = {"status": "skipped", "name": "apple-new"}
        if mode != "xcode-no-output":
            print(json.dumps([] if mode == "xcode-empty" else entries))
elif args[0] == "update":
    sys.exit(int(os.environ.get("MOCK_UPDATE_STATUS", "0")))
elif args[0] != "remove":
    raise AssertionError(args)
""".replace("#!/usr/bin/env python3", "#!" + sys.executable)
    )
    stub.chmod(0o755)
    script = sandbox / "setup.zsh"
    script.write_text(setup)
    subprocess.run(["zsh", "-n", str(script)], check=True)
    log = sandbox / "calls.jsonl"
    env = {"HOME": str(sandbox), "PATH": str(bins), "MOCK_LOG": str(log)}
    # Declare an externally installed skill through the real external resolver.
    # Fixture injection is local to this rendered script.
    script.write_text(
        render(
            '{{- $_ := set .skills "external" (list (dict "name" "external" "owner" "fixture-owner")) -}}'
            + (
                root
                / "home/.chezmoiscripts/run_onchange_after_200_setup-skills.sh.tmpl"
            ).read_text()
        )
    )

    def run(mode="ok", update_status="0"):
        log.unlink(missing_ok=True)
        result = subprocess.run(
            [shutil.which("zsh"), "-f", str(script)],
            env={**env, "MOCK_MODE": mode, "MOCK_UPDATE_STATUS": update_status},
            text=True,
            capture_output=True,
            check=False,
        )
        calls = [json.loads(line) for line in log.read_text().splitlines()]
        return result, calls

    result, calls = run()
    assert result.returncode == 0, result.stderr
    expected = [
        "update",
        "-g",
        "-y",
        "direct",
        "nested",
        "category-a",
        "category-b",
        "download",
        "alpha",
    ]
    assert expected in calls, calls
    assert ["remove", "undeclared", "-g", "--yes"] in calls, calls
    assert not any(call[0] == "remove" and "external" in call for call in calls), calls
    assert not any(call[0] == "add" and "--list" not in call for call in calls), calls
    assert not any("tdd" in call for call in calls), calls

    result, calls = run("missing-alpha")
    assert result.returncode == 0, result.stderr
    assert [call for call in calls if call[0] == "add" and "--list" not in call] == [
        ["add", "fixture/pstack", "--global", "--yes", "--skill", "alpha", "--agent", "fixture-agent"]
    ], calls

    result, calls = run("all-excluded")
    assert result.returncode == 0, result.stderr
    assert not any(call[0] == "add" and "--list" not in call for call in calls), calls
    assert [call for call in calls if call[0] == "update"] == [
        [name for name in expected if name != "alpha"]
    ], calls
    assert ["remove", "alpha", "-g", "--yes"] in calls, calls

    result, calls = run("missing")
    assert result.returncode == 0, result.stderr
    assert [
        "add",
        "fixture/repo/plugins/deep/skills",
        "--global",
        "--yes",
        "--full-depth",
        "--skill",
        "nested",
        "--agent",
        "fixture-agent",
    ] in calls, calls
    result, calls = run("missing-category")
    assert result.returncode == 0, result.stderr
    assert [
        "add",
        "fixture/repo/categories",
        "--global",
        "--yes",
        "--skill",
        "category-a",
        "--skill",
        "category-b",
        "--agent",
        "fixture-agent",
    ] in calls, calls
    assert expected in calls, "overlapping selectors must not duplicate update names"
    assert sum(call[0] == "list" and "--agent" in call for call in calls) == 1, calls
    for mode in (
        "inventory-failure",
        "resolve-failure",
        "install-failure",
        "invalid-agent",
    ):
        result, calls = run(mode)
        assert result.returncode != 0, (mode, result.stderr)
        assert not any(call[0] == "remove" for call in calls), calls
    result, calls = run(update_status="7")
    assert result.returncode != 0, result.stderr
    result, calls = run()
    assert result.returncode == 0 and expected in calls, "update failure must retry"
    script.write_text(
        render(
            '{{- $_ := set .skills "provider_groups" (dict) -}}'
            + (
                root
                / "home/.chezmoiscripts/run_onchange_after_200_setup-skills.sh.tmpl"
            ).read_text()
        )
    )
    result, calls = run()
    assert result.returncode == 0, result.stderr
    assert not any(call[0] == "update" for call in calls), (
        "empty selection must not update everything"
    )

    # Use the repository's actual Xcode provider with a stubbed export path.
    xcrun = bins / "xcrun"
    xcrun.write_text(
        '#!/bin/sh\n[ "$*" = "agent plugin path --plugin-format codex" ] && '
        '[ -n "$MOCK_XCODE_PLUGIN" ] && printf "%s\\n" "$MOCK_XCODE_PLUGIN"\n'
    )
    xcrun.chmod(0o755)
    xcode_prefix = (
        '{{- $_ := set .chezmoi "os" "darwin" -}}'
        '{{- $_ := set .skills "provider_groups" (pick .skills.provider_groups "00-xcode") -}}'
        '{{- $_ := set .skills "agents" (list "pi" "fixture-agent") -}}'
        '{{- $_ := set .tools "pi" (dict) -}}'
    )

    def render_xcode(plugin):
        result = capture(
            root, ["execute-template"], stdin=xcode_prefix + setup_template,
            env={"PATH": str(bins) + os.pathsep + os.environ["PATH"],
                 "MOCK_XCODE_PLUGIN": str(plugin)},
        )
        assert result.returncode == 0, result.stderr
        return result.stdout

    old = sandbox / "Exported Plugins" / "old" / "codex"
    new = sandbox / "Exported Plugins" / "new" / "codex"
    for plugin in (old, new):
        skill = plugin / "skills" / "apple-current"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text("---\nname: apple-current\n---\n")
    old_script = render_xcode(old)
    new_script = render_xcode(new)
    assert old_script != new_script, "Xcode build switch must trigger run_onchange"
    assert new_script == render_xcode(new), "same export must render identically"
    script.write_text(new_script)
    subprocess.run(["zsh", "-n", str(script)], check=True)

    for mode in ("xcode-add-failure", "xcode-partial", "xcode-empty", "xcode-no-output"):
        result, calls = run(mode)
        assert result.returncode != 0, (mode, result.stderr)
        assert not any(call[0] == "remove" for call in calls), calls
    result, calls = run("xcode")
    assert result.returncode == 0, result.stderr
    assert [call for call in calls if call[0] == "add"] == [
        ["add", str(new / "skills"), "--global", "--yes", "--json",
         "--skill", "*", "--agent", "pi", "fixture-agent"]
    ], calls
    assert not any(call[:2] == ["remove", "apple-current"] for call in calls), calls
    assert ["remove", "apple-retired", "-g", "--yes"] in calls, calls
    assert not any(call[0] == "update" for call in calls), calls

    unavailable = render_xcode("")
    script.write_text(unavailable)
    result, calls = run("xcode")
    assert result.returncode == 0, result.stderr
    assert not any(call[0] == "add" or call[1] in ("apple-current", "apple-retired")
                   for call in calls), calls
    assert ["remove", "undeclared", "-g", "--yes"] in calls, calls

    bare = sandbox / "Exported Plugins" / "bare" / "codex"
    (bare / "skills").mkdir(parents=True)
    assert render_xcode(bare) == unavailable, "skill-less export must keep installed snapshots"

    # Export Rex's embedded skill through the OpenCode-only project path.
    rex_prefix = (
        '{{- $group := list -}}{{- range includeTemplate "skills/providers" . | fromJson -}}'
        '{{- if eq .source "rex://skill" -}}{{- $group = append $group . -}}{{- end -}}{{- end -}}'
        '{{- $_ := set .skills "provider_groups" (dict "local" $group) -}}'
        '{{- $_ := set .skills "agents" (list "amp") -}}'
        '{{- $_ := set .tools "amp" (dict) -}}{{- $_ := set .tools "rex" (dict) -}}'
    )
    rex = bins / "rex"
    rex.write_text(
        "#!/bin/sh\n"
        "[ \"$*\" = \"--autostart=false skill setup --project --agent opencode\" ] || exit 9\n"
        "mkdir -p .agents/skills/rex\n"
        "printf '%s\n' 'embedded rex skill' > .agents/skills/rex/SKILL.md\n"
    )
    rex.chmod(0o755)
    for enabled in (True, False):
        gate = "" if enabled else '{{- $_ := set .tools "rex" (dict "when" (dict "enabled" false)) -}}'
        result = capture(root, ["execute-template"], stdin=rex_prefix + gate + setup_template)
        assert result.returncode == 0, result.stderr
        script.write_text(result.stdout)
        result, calls = run("rex")
        assert result.returncode == 0, result.stderr
        installs = [call for call in calls if call[0] == "add"]
        expected = ["add", str(sandbox / ".cache/rex/skill-export/.agents/skills/rex"),
                    "--global", "--yes", "--json", "--skill", "rex", "--agent", "amp"]
        assert installs == ([expected] if enabled else []), calls
        assert (["remove", "rex", "-g", "--yes"] in calls) != enabled
        assert not any(call[0] == "update" for call in calls)
    # Alias forwards scope, selected names and exit status without interpreting locks.
    short_script = sandbox / "shortcut.zsh"
    short_script.write_text(shortcut + "\nups nested\n")
    log.unlink()
    result = subprocess.run(
        [shutil.which("zsh"), "-f", str(short_script)],
        env={**env, "MOCK_UPDATE_STATUS": "7"},
        capture_output=True,
        check=False,
    )
    assert result.returncode == 7, result.stderr
    assert json.loads(log.read_text()) == ["update", "-g", "-y", "nested"]

# Reusing a switch must preserve each provider's own agent conditions.
conditions = {"enabled": {"tool": ["custom-slug"]}}
shared = {"owner": "shared"}
items = [shared, {**shared, "when": conditions}, {"owner": "off"}, {"tool": "off"}]
batch = {
    "agents": [{"name": "custom-slug", "owner": "shared"}, "other"],
    "tools": {"shared": {}, "off": {"when": {"enabled": False}}},
    "items": items,
}
resolve = '{{ includeTemplate "skills/resolved" $ctx }}'
prefix = context_overlay(batch, clear=("tools",))
rows = json.loads(render(resolve, prefix=prefix))
assert [row["agents"] for row in rows] == [
    ["custom-slug", "other"], ["custom-slug"], [], ["custom-slug", "other"],
]
providers = [
    {"name": str(i), "description": "", "execution": {"type": "stdio", "cmd": "true"}, **item}
    for i, item in enumerate(items)
]
servers = '{{ includeTemplate "mcp/servers" $ctx }}'
patch = {"tools": batch["tools"], "mcp": {"providers": providers}, "tool": "pi"}
prefix = context_overlay(patch, clear=("tools", "mcp"))
assert [s["enabled"] for s in json.loads(render(servers, prefix=prefix))] == [True, False, False, True]

batch["agents"] = [{"name": "custom-slug", "owner": "missing"}]
batch["items"] = [{"owner": "off"}]
prefix = context_overlay(batch, clear=("tools",))
assert json.loads(render(resolve, prefix=prefix))[0]["agents"] == []
batch["items"].append(shared)
prefix = context_overlay(batch, clear=("tools",))
result = capture(root, ["execute-template"], stdin=prefix + resolve)
assert result.returncode and 'unknown tool "missing"' in result.stderr

print(
    "ok skills: nested/URL/wildcard updates, Xcode snapshots, shared owners, cleanup guards, retry and shortcut"
)
