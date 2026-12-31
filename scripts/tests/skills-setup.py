#!/usr/bin/env python3
"""Check skills-sync reconciliation, manifest rendering, and the update shortcut offline."""

import http.server
import json
import os
import shutil
import socketserver
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

from _testlib import capture, context_overlay
from _testlib import render as render_template

root = Path(sys.argv[1]).resolve()
skills_sync = root / "home/bin/executable_skills-sync"
setup_template = (
    root / "home/.chezmoiscripts/run_onchange_after_200_setup-skills.sh.tmpl"
).read_text()
manifest_template = (
    root / "home/dot_config/skills-sync/manifest.json.tmpl"
).read_text()


def render(source, prefix=""):
    return render_template(root, source, prefix=prefix)


# 1. Live manifest & setup script render cleanly; pstack excludes agy/cursor/claude-code.
live_manifest = json.loads(render(manifest_template))
assert live_manifest["store"] == ".local/share/skills-store"
agent_dirs = {a["name"]: a["dir"] for a in live_manifest["agents"]}
assert ".agents/skills" not in agent_dirs.values(), agent_dirs
assert agent_dirs["antigravity-cli"] == ".gemini/config/skills"
pstack_rows = [
    p for p in live_manifest["providers"] if p["source"] == "backnotprop/pstack"
]
if pstack_rows:
    pstack_agents = set(pstack_rows[0]["agents"])
    assert not (pstack_agents & {"claude-code", "cursor", "antigravity-cli"}), pstack_agents

live_setup = render(setup_template)
subprocess.run([shutil.which("zsh"), "-n"], input=live_setup, text=True, check=True)

zshrc = render((root / "home/dot_zshrc.tmpl").read_text())
shortcut = next(
    (line for line in zshrc.splitlines() if line.startswith("alias ups=")), None
)
assert shortcut == 'alias ups="skills-sync update"', shortcut


def make_skill(parent: Path, folder: str, name: str | None = None, body: str = "body") -> Path:
    d = parent / folder
    d.mkdir(parents=True, exist_ok=True)
    header = f"---\nname: {name or folder}\ndescription: test\n---\n{body}\n"
    (d / "SKILL.md").write_text(header, encoding="utf-8")
    return d


http_hits: list[str] = []


def start_http_fixture(web_root: Path):
    class QuietHandler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(web_root), **kwargs)

        def do_GET(self):
            http_hits.append(self.path)
            super().do_GET()

        def log_message(self, format, *args):  # noqa: A002
            pass

    server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), QuietHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://127.0.0.1:{port}"


with tempfile.TemporaryDirectory() as tmp:
    sandbox = Path(tmp)
    home = sandbox / "home"
    home.mkdir()
    bins = home / "bin"
    bins.mkdir()
    installed_sync = bins / "skills-sync"
    shutil.copy2(skills_sync, installed_sync)
    installed_sync.chmod(0o755)

    # Local skill sources simulating direct, nested full_depth, wildcard+except, and HTTP.
    src_direct = sandbox / "src-direct"
    make_skill(src_direct, "direct")

    src_nested = sandbox / "src-nested"
    make_skill(src_nested / "deep" / "sub", "nested")

    src_pstack = sandbox / "src-pstack"
    make_skill(src_pstack / "skills", "alpha")
    make_skill(src_pstack / "skills", "tdd")

    src_categories = sandbox / "src-categories"
    make_skill(src_categories / "skills", "category-a")
    make_skill(src_categories / "skills", "category-b")

    web_root = sandbox / "web"
    (web_root / "direct").mkdir(parents=True)
    (web_root / "direct" / "SKILL.md").write_text(
        "---\nname: download\ndescription: direct url\n---\nv1\n", encoding="utf-8"
    )
    wk_dir = web_root / "wk" / ".well-known" / "skills"
    (wk_dir / "sentry-test" / "references").mkdir(parents=True)
    (wk_dir / "index.json").write_text(
        json.dumps(
            {
                "skills": [
                    {
                        "name": "sentry-test",
                        "files": ["SKILL.md", "references/cli.md"],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    (wk_dir / "sentry-test" / "SKILL.md").write_text(
        "---\nname: sentry-test\ndescription: wk\n---\nwk-v1\n", encoding="utf-8"
    )
    (wk_dir / "sentry-test" / "references" / "cli.md").write_text(
        "ref-v1\n", encoding="utf-8"
    )

    server, base_url = start_http_fixture(web_root)
    try:
        env = {
            **os.environ,
            "HOME": str(home),
            "XDG_STATE_HOME": str(home / ".local" / "state"),
            "PATH": str(bins) + os.pathsep + os.environ.get("PATH", ""),
        }

        def run_sync(*args, manifest_obj=None, check_path=None):
            mpath = check_path or (home / ".config" / "skills-sync" / "manifest.json")
            if manifest_obj is not None:
                mpath.parent.mkdir(parents=True, exist_ok=True)
                mpath.write_text(json.dumps(manifest_obj), encoding="utf-8")
            return subprocess.run(
                [sys.executable, str(installed_sync), *args, "--manifest", str(mpath)],
                env=env,
                text=True,
                capture_output=True,
                check=False,
            )

        # Seed legacy/undeclared entries, dot-prefixed built-in dir, external skill,
        # and an external symlink target to test strict declarative cleanup safety.
        legacy_agents_skills = home / ".agents" / "skills"
        make_skill(legacy_agents_skills, "legacy-old")
        make_skill(legacy_agents_skills, "untracked-global")
        make_skill(legacy_agents_skills, "external-keep")
        external_target = sandbox / "external-symlink-target"
        make_skill(external_target, "payload")
        dir_a = home / ".agent-a" / "skills"
        dir_b = home / ".agent-b" / "skills"
        dir_off = home / ".agent-off" / "skills"
        dir_a.mkdir(parents=True)
        dir_off.mkdir(parents=True)
        os.symlink(os.path.relpath(legacy_agents_skills / "legacy-old", dir_a), dir_a / "legacy-old")
        os.symlink(os.path.relpath(legacy_agents_skills / "external-keep", dir_a), dir_a / "external-keep")
        os.symlink(str(external_target), dir_a / "stray-link")
        make_skill(dir_a, "undeclared-dir")
        make_skill(dir_a, ".system")

        base_manifest = {
            "store": ".local/share/skills-store",
            "agents": [
                {"name": "agent-a", "dir": ".agent-a/skills", "enabled": True},
                {"name": "agent-b", "dir": ".agent-b/skills", "enabled": True},
                {"name": "agent-off", "dir": ".agent-off/skills", "enabled": False},
            ],
            "external": ["external-keep"],
            "providers": [
                {
                    "source": str(src_direct),
                    "patterns": ["direct"],
                    "except": [],
                    "full_depth": False,
                    "agents": ["agent-a", "agent-b"],
                },
                {
                    "source": str(src_nested),
                    "patterns": ["nested"],
                    "except": [],
                    "full_depth": True,
                    "agents": ["agent-a"],
                },
                {
                    "source": str(src_pstack),
                    "patterns": ["*"],
                    "except": ["tdd"],
                    "full_depth": False,
                    "agents": ["agent-b"],
                },
                {
                    "source": str(src_categories),
                    "patterns": ["*", "category-*", "category-a"],
                    "except": [],
                    "full_depth": False,
                    "agents": ["agent-a"],
                },
                {
                    "source": f"{base_url}/direct/SKILL.md",
                    "patterns": ["download"],
                    "except": [],
                    "full_depth": False,
                    "agents": ["agent-a"],
                },
                {
                    "source": f"{base_url}/wk",
                    "patterns": ["sentry-test"],
                    "except": [],
                    "full_depth": False,
                    "agents": ["agent-a"],
                },
            ],
        }

        res = run_sync("apply", "--update", manifest_obj=base_manifest)
        assert res.returncode == 0, res.stderr
        assert "[1/2]" in res.stdout and "[2/2]" in res.stdout, res.stdout
        assert "Synced 7 skills across 2 agents" in res.stdout, res.stdout

        # Per-agent isolation: agent-a does NOT get alpha; agent-b gets ONLY direct + alpha.
        assert (dir_a / "direct").is_symlink()
        assert (dir_a / "nested").is_symlink()
        assert (dir_a / "category-a").is_symlink()
        assert (dir_a / "category-b").is_symlink()
        assert (dir_a / "download" / "SKILL.md").read_text().strip().endswith("v1")
        assert (dir_a / "sentry-test" / "references" / "cli.md").read_text().strip() == "ref-v1"
        assert not (dir_a / "alpha").exists()
        assert not (dir_a / "tdd").exists()

        assert (dir_b / "direct").is_symlink()
        assert (dir_b / "alpha").is_symlink()
        assert not (dir_b / "tdd").exists()
        assert not (dir_b / "nested").exists()

        # Strict declarative cleanup: undeclared dirs/symlinks removed (never following
        # external symlinks); external-protected and dot-prefixed built-in dirs preserved.
        assert not (dir_a / "legacy-old").exists() and not (dir_a / "legacy-old").is_symlink()
        assert not (dir_a / "undeclared-dir").exists()
        assert not (dir_a / "stray-link").exists() and not (dir_a / "stray-link").is_symlink()
        assert (external_target / "payload" / "SKILL.md").is_file(), "must not follow deleted symlinks"
        assert not (legacy_agents_skills / "legacy-old").exists()
        assert not (legacy_agents_skills / "untracked-global").exists()
        assert (dir_a / ".system").is_dir() and not (dir_a / ".system").is_symlink()
        assert (dir_a / "external-keep").is_symlink()
        assert (legacy_agents_skills / "external-keep").is_dir()
        # No managed skills leaked into ~/.agents/skills.
        assert not (legacy_agents_skills / "alpha").exists()
        assert not (legacy_agents_skills / "direct").exists()

        # Dropping an external skill (disabled owner) reaps it from both shared and agent dirs.
        drop_ext = json.loads(json.dumps(base_manifest))
        drop_ext["external"] = []
        res = run_sync("apply", manifest_obj=drop_ext)
        assert res.returncode == 0, res.stderr
        assert not (dir_a / "external-keep").exists() and not (dir_a / "external-keep").is_symlink()
        assert not (legacy_agents_skills / "external-keep").exists()

        # Disabling a skill for one agent removes ONLY that agent's symlink.
        narrowed = json.loads(json.dumps(base_manifest))
        narrowed["providers"][0]["agents"] = ["agent-b"]  # remove direct from agent-a
        res = run_sync("apply", manifest_obj=narrowed)
        assert res.returncode == 0, res.stderr
        assert not (dir_a / "direct").exists() and not (dir_a / "direct").is_symlink()
        assert (dir_b / "direct").is_symlink()

        # Disabling an agent entirely cleans its managed symlinks without deleting unmanaged files.
        disabled_b = json.loads(json.dumps(narrowed))
        disabled_b["agents"][1]["enabled"] = False
        res = run_sync("apply", manifest_obj=disabled_b)
        assert res.returncode == 0, res.stderr
        assert not (dir_b / "direct").exists()
        assert not (dir_b / "alpha").exists()

        # Restore base_manifest and test all-excluded removes alpha.
        res = run_sync("apply", manifest_obj=base_manifest)
        assert res.returncode == 0, res.stderr
        assert (dir_b / "alpha").is_symlink()

        all_excl = json.loads(json.dumps(base_manifest))
        all_excl["providers"][2]["except"] = ["alpha", "tdd"]
        res = run_sync("apply", manifest_obj=all_excl)
        assert res.returncode == 0, res.stderr
        assert not (dir_b / "alpha").exists()

        # Failure guard: a failing provider must return nonzero and skip all cleanup.
        res = run_sync("apply", manifest_obj=base_manifest)
        assert res.returncode == 0, res.stderr
        broken = json.loads(json.dumps(base_manifest))
        broken["providers"].append(
            {
                "source": str(sandbox / "does-not-exist"),
                "patterns": ["missing"],
                "except": [],
                "full_depth": False,
                "agents": ["agent-a"],
            }
        )
        broken["providers"][0]["agents"] = []  # would normally unlink direct
        res = run_sync("apply", manifest_obj=broken)
        assert res.returncode != 0
        assert (dir_a / "direct").is_symlink(), "cleanup must not run on provider failure"

        # Remote prefetch failure in thread pool must also disable cleanup and return nonzero.
        broken_url = json.loads(json.dumps(base_manifest))
        broken_url["providers"].append(
            {
                "source": f"{base_url}/missing/SKILL.md",
                "patterns": ["missing-url"],
                "except": [],
                "full_depth": False,
                "agents": ["agent-a"],
            }
        )
        broken_url["providers"][0]["agents"] = []
        res = run_sync("apply", "--update", manifest_obj=broken_url)
        assert res.returncode != 0
        assert "failed" in res.stderr, res.stderr
        assert (dir_a / "direct").is_symlink(), "cleanup must not run on prefetch failure"

        # Selective update (`ups <skill>`): updates only matching skill, rejects unknown name.
        (web_root / "direct" / "SKILL.md").write_text(
            "---\nname: download\ndescription: direct url\n---\nv2\n", encoding="utf-8"
        )
        (wk_dir / "sentry-test" / "references" / "cli.md").write_text("ref-v2\n", encoding="utf-8")
        res = run_sync("update", "download", manifest_obj=base_manifest)
        assert res.returncode == 0, res.stderr
        assert (dir_a / "download" / "SKILL.md").read_text().strip().endswith("v2")
        assert (dir_a / "sentry-test" / "references" / "cli.md").read_text().strip() == "ref-v1"

        res = run_sync("update", "nonexistent-skill", manifest_obj=base_manifest)
        assert res.returncode != 0

        # `list --json --agent` reports only that agent's managed skills.
        res = run_sync("list", "--agent", "agent-b", "--json", manifest_obj=base_manifest)
        assert res.returncode == 0, res.stderr
        listed = json.loads(res.stdout)
        assert listed[0]["skills"] == ["alpha", "direct"], listed

        # Xcode snapshot provider via actual template rendering & onchange hash check.
        xcrun = bins / "xcrun"
        xcrun.write_text(
            '#!/bin/sh\n[ "$*" = "agent plugin path --plugin-format codex" ] && '
            '[ -n "$MOCK_XCODE_PLUGIN" ] && printf "%s\\n" "$MOCK_XCODE_PLUGIN"\n',
            encoding="utf-8",
        )
        xcrun.chmod(0o755)
        xcode_prefix = (
            '{{- $_ := set .chezmoi "os" "darwin" -}}'
            '{{- $_ := set . "host_env" "personal" -}}'
            '{{- $_ := set .skills "provider_groups" (pick .skills.provider_groups "00-xcode") -}}'
            '{{- $_ := set .skills "agents" (list (dict "name" "pi" "dir" ".pi-test/skills")) -}}'
            '{{- $_ := set .tools "pi" (dict) -}}'
        )

        def render_xcode(tmpl, plugin):
            result = capture(
                root,
                ["execute-template"],
                stdin=xcode_prefix + tmpl,
                env={
                    "PATH": str(bins) + os.pathsep + os.environ.get("PATH", ""),
                    "MOCK_XCODE_PLUGIN": str(plugin),
                    "CI": "",
                    "GITHUB_ACTIONS": "",
                },
            )
            assert result.returncode == 0, result.stderr
            return result.stdout

        old_xc = sandbox / "Exported Plugins" / "old" / "codex"
        new_xc = sandbox / "Exported Plugins" / "new" / "codex"
        make_skill(old_xc / "skills", "apple-current")
        make_skill(old_xc / "skills", "apple-retired")
        make_skill(new_xc / "skills", "apple-current")
        make_skill(new_xc / "skills", "apple-new")

        old_setup = render_xcode(setup_template, old_xc)
        new_setup = render_xcode(setup_template, new_xc)
        assert old_setup != new_setup, "Xcode build switch must trigger run_onchange"
        assert new_setup == render_xcode(setup_template, new_xc)

        pi_dir = home / ".pi-test" / "skills"
        res = run_sync("apply", manifest_obj=json.loads(render_xcode(manifest_template, old_xc)))
        assert res.returncode == 0, res.stderr
        assert (pi_dir / "apple-current").is_symlink()
        assert (pi_dir / "apple-retired").is_symlink()

        res = run_sync("apply", manifest_obj=json.loads(render_xcode(manifest_template, new_xc)))
        assert res.returncode == 0, res.stderr
        assert (pi_dir / "apple-current").is_symlink()
        assert (pi_dir / "apple-new").is_symlink()
        assert not (pi_dir / "apple-retired").exists()

        # Unavailable or skill-less Xcode export keeps previous snapshot intact.
        bare_xc = sandbox / "Exported Plugins" / "bare" / "codex"
        (bare_xc / "skills").mkdir(parents=True)
        assert render_xcode(setup_template, bare_xc) == render_xcode(setup_template, "")
        res = run_sync("apply", manifest_obj=json.loads(render_xcode(manifest_template, "")))
        assert res.returncode == 0, res.stderr
        assert (pi_dir / "apple-current").is_symlink()
        assert (pi_dir / "apple-new").is_symlink()

        # Rex embedded snapshot export: enabled links it, disabled cleans it up.
        rex_bin = bins / "rex"
        rex_bin.write_text(
            "#!/bin/sh\n"
            '[ "$*" = "--autostart=false skill setup --project --agent opencode" ] || exit 9\n'
            "mkdir -p .agents/skills/rex\n"
            "printf '%s\\n' '---' 'name: rex' '---' 'embedded' > .agents/skills/rex/SKILL.md\n",
            encoding="utf-8",
        )
        rex_bin.chmod(0o755)
        rex_prefix = (
            '{{- $group := list -}}{{- range includeTemplate "skills/providers" . | fromJson -}}'
            '{{- if eq .source "rex://skill" -}}{{- $group = append $group . -}}{{- end -}}{{- end -}}'
            '{{- $_ := set .skills "provider_groups" (dict "local" $group) -}}'
            '{{- $_ := set .skills "agents" (list (dict "name" "amp" "dir" ".amp-test/skills")) -}}'
            '{{- $_ := set .tools "amp" (dict) -}}{{- $_ := set .tools "rex" (dict) -}}'
        )
        amp_dir = home / ".amp-test" / "skills"
        for enabled in (True, False):
            gate = "" if enabled else '{{- $_ := set .tools "rex" (dict "when" (dict "enabled" false)) -}}'
            m = json.loads(render(manifest_template, prefix=rex_prefix + gate))
            res = run_sync("apply", manifest_obj=m)
            assert res.returncode == 0, res.stderr
            assert (amp_dir / "rex").is_symlink() == enabled
            assert (home / ".local/share/skills-store/snapshots/rex").exists() == enabled
            assert ("snapshot rex://skill" in res.stdout) == enabled

        # Keep the same manifest across the simulated Homebrew upgrade.
        def tb_manifest(os_name="darwin", owner=True):
            tool = "(dict)" if owner else '(dict "when" (dict "enabled" false))'
            prefix = (
                '{{- $_ := set .chezmoi "os" "%s" -}}' % os_name
                + '{{- $_ := set . "host_env" "personal" -}}'
                + '{{- $kept := list -}}'
                + '{{- range includeTemplate "skills/providers" . | fromJson -}}'
                + '{{- if hasPrefix "terminal-browser://" .source -}}'
                + '{{- $kept = append $kept . -}}{{- end -}}{{- end -}}'
                + '{{- $_ := set .skills "provider_groups" (dict "local" $kept) -}}'
                + '{{- $_ := set .skills "agents" (list '
                + '(dict "name" "claude-code" "dir" ".tb-claude/skills") '
                + '(dict "name" "codex" "dir" ".tb-codex/skills") '
                + '(dict "name" "pi" "dir" ".tb-pi/skills")) -}}'
                + '{{- $_ := set .tools "claude-code" (dict) -}}'
                + '{{- $_ := set .tools "codex" (dict) -}}'
                + '{{- $_ := set .tools "pi" (dict) -}}'
                + '{{- $_ := set .tools "terminal-browser" %s -}}' % tool
            )
            return json.loads(render(manifest_template, prefix=prefix))

        routed = tb_manifest()
        by_source = {row["source"]: row for row in routed["providers"]}
        assert set(by_source) == {"terminal-browser://default", "terminal-browser://codex"}
        assert by_source["terminal-browser://default"]["agents"] == ["claude-code", "pi"]
        assert by_source["terminal-browser://default"]["patterns"] == ["terminal-browser"]
        assert by_source["terminal-browser://codex"]["agents"] == ["codex"]
        assert by_source["terminal-browser://codex"]["patterns"] == ["terminal-browser"]
        assert tb_manifest(os_name="linux")["providers"] == []
        assert tb_manifest(owner=False)["providers"] == []

        def stage_cask(version: str, default_body: str, codex_body: str) -> Path:
            cask = sandbox / "Caskroom" / "terminal-browser" / version / "terminal-browser"
            launcher = cask / "bin" / "terminal-browser"
            launcher.parent.mkdir(parents=True, exist_ok=True)
            launcher.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            launcher.chmod(0o755)
            make_skill(cask / "skills" / "default", "terminal-browser", body=default_body)
            make_skill(cask / "skills" / "codex", "terminal-browser", body=codex_body)
            return cask

        def point_cli(cask: Path) -> None:
            link = bins / "terminal-browser"
            if link.is_symlink() or link.exists():
                link.unlink()
            link.symlink_to(cask / "bin" / "terminal-browser")

        def linked_skill(agent_dir: Path) -> Path:
            link = agent_dir / "terminal-browser"
            assert link.is_symlink(), agent_dir
            target = link.resolve(strict=True)
            assert target.is_relative_to(home.resolve() / ".local/share/skills-store/snapshots"), target
            skill_md = target / "SKILL.md"
            assert skill_md.is_file() and not skill_md.is_symlink()
            return target

        claude_dir = home / ".tb-claude" / "skills"
        codex_dir = home / ".tb-codex" / "skills"
        pi_dir = home / ".tb-pi" / "skills"
        old_cask = stage_cask("0.1.0", "default-v1", "codex-v1")
        point_cli(old_cask)
        res = run_sync("apply", manifest_obj=routed)
        assert res.returncode == 0, res.stderr
        assert "default-v1" in linked_skill(claude_dir).joinpath("SKILL.md").read_text()
        assert "default-v1" in linked_skill(pi_dir).joinpath("SKILL.md").read_text()
        assert linked_skill(pi_dir) == linked_skill(claude_dir)
        assert "codex-v1" in linked_skill(codex_dir).joinpath("SKILL.md").read_text()
        assert linked_skill(codex_dir) != linked_skill(pi_dir)

        # Upgrade repoints the CLI symlink and deletes the old cask. The
        # snapshot is a copy, so it stays readable until the next apply.
        new_cask = stage_cask("0.2.0", "default-v2", "codex-v2")
        point_cli(new_cask)
        shutil.rmtree(old_cask)
        assert not old_cask.exists()
        assert "default-v1" in linked_skill(pi_dir).joinpath("SKILL.md").read_text()
        assert "codex-v1" in linked_skill(codex_dir).joinpath("SKILL.md").read_text()

        res = run_sync("apply", manifest_obj=routed)
        assert res.returncode == 0, res.stderr
        assert "default-v2" in linked_skill(pi_dir).joinpath("SKILL.md").read_text()
        assert "default-v2" in linked_skill(claude_dir).joinpath("SKILL.md").read_text()
        assert "codex-v2" in linked_skill(codex_dir).joinpath("SKILL.md").read_text()
        assert "default-v1" not in linked_skill(pi_dir).joinpath("SKILL.md").read_text()
        assert "codex-v1" not in linked_skill(codex_dir).joinpath("SKILL.md").read_text()
        assert new_cask.is_dir()

        res = run_sync("apply", manifest_obj=tb_manifest(owner=False))
        assert res.returncode == 0, res.stderr
        for directory in (pi_dir, claude_dir, codex_dir):
            assert not os.path.lexists(directory / "terminal-browser")

        # Weekly setup retries one failed remote, repairs links, then cleans up.
        period_manifest = home / ".config" / "skills-sync" / "period.json"
        period_manifest.parent.mkdir(parents=True, exist_ok=True)
        period_manifest.write_text(json.dumps(base_manifest), encoding="utf-8")
        direct_skill = web_root / "direct" / "SKILL.md"
        wk_file = wk_dir / "sentry-test" / "references" / "cli.md"
        saved_wk = wk_file.read_text(encoding="utf-8")
        wk_file.unlink()
        http_hits.clear()

        def run_setup():
            return subprocess.run(
                [shutil.which("zsh"), "-s"],
                input=live_setup,
                text=True,
                capture_output=True,
                env={**env, "SKILLS_SYNC_MANIFEST": str(period_manifest)},
            )

        def direct_text():
            return (dir_a / "download" / "SKILL.md").read_text(encoding="utf-8")

        def hit_count(prefix: str) -> int:
            return sum(path.startswith(prefix) for path in http_hits)

        res = run_setup()
        assert res.returncode != 0, res.stderr
        assert direct_text().strip().endswith("v2")
        assert hit_count("/direct/") == 1
        assert hit_count("/wk/") == 4
        direct_skill.write_text(
            "---\nname: download\ndescription: direct url\n---\nv3\n", encoding="utf-8"
        )
        (dir_a / "download").unlink()
        make_skill(dir_a, "junk-week")
        res = run_setup()
        assert res.returncode != 0, res.stderr
        assert (dir_a / "download").is_symlink()
        assert direct_text().strip().endswith("v2")
        assert hit_count("/direct/") == 1
        assert hit_count("/wk/") == 8
        assert (dir_a / "junk-week").is_dir()

        wk_file.write_text(saved_wk, encoding="utf-8")
        (src_direct / "direct" / "SKILL.md").write_text(
            "---\nname: direct\ndescription: test\n---\nlocal-week\n", encoding="utf-8"
        )
        res = run_setup()
        assert res.returncode == 0, res.stderr
        assert direct_text().strip().endswith("v2")
        assert hit_count("/direct/") == 1
        assert hit_count("/wk/") == 12
        assert "local-week" in (dir_a / "direct" / "SKILL.md").read_text(encoding="utf-8")
        assert not (dir_a / "junk-week").exists()
        assert (dir_a / "sentry-test" / "references" / "cli.md").read_text(encoding="utf-8") == saved_wk

        def write_download(body: str) -> None:
            direct_skill.write_text(
                f"---\nname: download\ndescription: direct url\n---\n{body}\n", encoding="utf-8"
            )

        write_download("v4")
        res = run_sync("apply", "--update", "--refresh-period", "P1", manifest_obj=base_manifest)
        assert res.returncode == 0, res.stderr
        assert direct_text().strip().endswith("v4")
        held_hits = hit_count("/direct/")
        write_download("v4-skipped")
        res = run_sync("apply", "--update", "--refresh-period", "P1", manifest_obj=base_manifest)
        assert res.returncode == 0, res.stderr
        assert direct_text().strip().endswith("v4")
        assert hit_count("/direct/") == held_hits
        write_download("v5")
        res = run_sync("apply", "--update", "--refresh-period", "P2", manifest_obj=base_manifest)
        assert res.returncode == 0, res.stderr
        assert direct_text().strip().endswith("v5")

        configured = json.loads(json.dumps(base_manifest))
        configured["providers"][4]["full_depth"] = True
        write_download("v6")
        res = run_sync("apply", "--update", "--refresh-period", "P2", manifest_obj=configured)
        assert res.returncode == 0, res.stderr
        assert direct_text().strip().endswith("v6")
        configured["providers"][4]["full_depth"] = False
        write_download("v7")
        res = run_sync("apply", "--update", "--refresh-period", "P2", manifest_obj=configured)
        assert res.returncode == 0, res.stderr
        assert direct_text().strip().endswith("v7")

        direct_skill.write_text(
            "---\nname: other\ndescription: direct url\n---\nv7\n", encoding="utf-8"
        )
        res = run_sync("apply", "--update", "--refresh-period", "P3", manifest_obj=base_manifest)
        assert res.returncode != 0
        assert "No skills matched" in res.stderr
        write_download("v8")
        res = run_sync("apply", "--update", "--refresh-period", "P3", manifest_obj=base_manifest)
        assert res.returncode == 0, res.stderr
        assert direct_text().strip().endswith("v8")

        write_download("v9")
        res = run_sync("update", "download", manifest_obj=base_manifest)
        assert res.returncode == 0, res.stderr
        assert direct_text().strip().endswith("v9")
        write_download("v10")
        res = run_sync("apply", "--update", manifest_obj=base_manifest)
        assert res.returncode == 0, res.stderr
        assert direct_text().strip().endswith("v10")
        kept_hits = hit_count("/direct/")
        write_download("v10-skipped")
        res = run_sync("apply", "--update", "--refresh-period", "P3", manifest_obj=base_manifest)
        assert res.returncode == 0, res.stderr
        assert direct_text().strip().endswith("v10")
        assert hit_count("/direct/") == kept_hits

        shutil.rmtree((dir_a / "download").resolve().parent)
        write_download("v11")
        res = run_sync("apply", "--update", "--refresh-period", "P3", manifest_obj=base_manifest)
        assert res.returncode == 0, res.stderr
        assert direct_text().strip().endswith("v11")

        gh_repo = sandbox / "gh-src"
        make_skill(gh_repo / "skills-a", "skill-a", body="ga1")
        make_skill(gh_repo / "skills-b", "skill-b", body="gb1")
        git_env = {
            "PATH": os.environ["PATH"],
            "HOME": str(sandbox / "git-home"),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": "/dev/null",
        }
        (sandbox / "git-home").mkdir()
        git = ["git", "-C", str(gh_repo)]
        subprocess.run([*git, "init", "-b", "main"], check=True, env=git_env, capture_output=True)
        subprocess.run([*git, "config", "user.email", "t@example.com"], check=True, env=git_env)
        subprocess.run([*git, "config", "user.name", "t"], check=True, env=git_env)
        subprocess.run([*git, "config", "commit.gpgsign", "false"], check=True, env=git_env)
        subprocess.run([*git, "add", "."], check=True, env=git_env)
        subprocess.run([*git, "commit", "-m", "init"], check=True, env=git_env, capture_output=True)
        for key in [name for name in env if name.startswith("GIT_")]:
            del env[key]
        env["GIT_CONFIG_NOSYSTEM"] = "1"
        env["GIT_CONFIG_GLOBAL"] = "/dev/null"
        env["GIT_ALLOW_PROTOCOL"] = "file"
        env["GIT_CONFIG_COUNT"] = "1"
        env["GIT_CONFIG_KEY_0"] = f"url.{gh_repo.resolve().as_uri()}/.insteadOf"
        env["GIT_CONFIG_VALUE_0"] = "https://github.com/fixtureowner/fixturerepo.git"

        def gh_row(sub: str, pattern: str, full_depth: bool = False) -> dict:
            return {
                "source": f"fixtureowner/fixturerepo/{sub}",
                "patterns": [pattern],
                "except": [],
                "full_depth": full_depth,
                "agents": ["agent-a"],
            }

        gh_manifest = {
            "store": ".local/share/skills-store",
            "agents": [{"name": "agent-a", "dir": ".agent-a/skills", "enabled": True}],
            "external": [],
            "providers": [gh_row("skills-a", "skill-a"), gh_row("skills-b", "skill-b")],
        }
        res = run_sync("apply", "--update", "--refresh-period", "P2", manifest_obj=gh_manifest)
        assert res.returncode == 0, res.stderr + res.stdout
        assert res.stdout.count("clone fixtureowner/fixturerepo") == 1
        assert "ga1" in (dir_a / "skill-a" / "SKILL.md").read_text(encoding="utf-8")
        assert (dir_a / "skill-b").is_symlink()
        res = run_sync("apply", "--update", "--refresh-period", "P2", manifest_obj=gh_manifest)
        assert res.returncode == 0, res.stderr
        assert "fixtureowner/fixturerepo" not in res.stdout
        (gh_repo / "skills-a" / "skill-a" / "SKILL.md").write_text(
            "---\nname: skill-a\ndescription: test\n---\nga2\n", encoding="utf-8"
        )
        subprocess.run([*git, "add", "."], check=True, env=git_env)
        subprocess.run([*git, "commit", "-m", "upd"], check=True, env=git_env, capture_output=True)
        gh_manifest["providers"][1]["full_depth"] = True
        res = run_sync("apply", "--update", "--refresh-period", "P2", manifest_obj=gh_manifest)
        assert res.returncode == 0, res.stderr + res.stdout
        assert res.stdout.count("update fixtureowner/fixturerepo") == 1
        assert "ga2" in (dir_a / "skill-a" / "SKILL.md").read_text(encoding="utf-8")

        # 1. Conflict detection: same installed name from two providers for one agent fails
        # without overwriting existing links or running cleanup; disjoint agents succeed.
        src_conflict_1 = sandbox / "src-conflict-1"
        src_conflict_2 = sandbox / "src-conflict-2"
        make_skill(src_conflict_1, "tdd", body="from-1")
        make_skill(src_conflict_2, "tdd", body="from-2")
        disjoint_manifest = {
            "store": ".local/share/skills-store",
            "agents": [
                {"name": "agent-a", "dir": ".agent-a/skills", "enabled": True},
                {"name": "agent-b", "dir": ".agent-b/skills", "enabled": True},
            ],
            "external": [],
            "providers": [
                {
                    "source": str(src_conflict_1),
                    "patterns": ["tdd"],
                    "except": [],
                    "full_depth": False,
                    "agents": ["agent-a"],
                },
                {
                    "source": str(src_conflict_2),
                    "patterns": ["tdd"],
                    "except": [],
                    "full_depth": False,
                    "agents": ["agent-b"],
                },
            ],
        }
        res = run_sync("apply", manifest_obj=disjoint_manifest)
        assert res.returncode == 0, res.stderr
        assert "from-1" in (dir_a / "tdd" / "SKILL.md").read_text(encoding="utf-8")
        assert "from-2" in (dir_b / "tdd" / "SKILL.md").read_text(encoding="utf-8")

        orig_tdd_target = os.readlink(dir_a / "tdd")
        make_skill(dir_a, "keep-on-conflict")
        conflict_manifest = json.loads(json.dumps(disjoint_manifest))
        conflict_manifest["providers"][1]["agents"] = ["agent-a", "agent-b"]
        res = run_sync("apply", manifest_obj=conflict_manifest)
        assert res.returncode != 0
        assert "agent-a" in res.stderr and "tdd" in res.stderr, res.stderr
        assert str(src_conflict_1) in res.stderr and str(src_conflict_2) in res.stderr, res.stderr
        assert os.readlink(dir_a / "tdd") == orig_tdd_target
        assert (dir_a / "keep-on-conflict").is_dir(), "cleanup must not run on conflict"
        remove_target = dir_a / "keep-on-conflict"
        shutil.rmtree(remove_target)

        # 2. Invalid prefix values fail cleanly.
        for bad_prefix in ("matt", "matt:", "Matt-", "-matt-"):
            bad_manifest = json.loads(json.dumps(conflict_manifest))
            bad_manifest["providers"][1]["prefix"] = bad_prefix
            res = run_sync("apply", manifest_obj=bad_manifest)
            assert res.returncode != 0, f"expected failure for prefix={bad_prefix!r}"
            assert "Invalid skill prefix" in res.stderr, res.stderr

        # 3. Explicit prefix resolves conflict and rewrites bare, quoted, commented,
        # and missing-name SKILL.md frontmatters without modifying upstream sources.
        src_fm = sandbox / "src-fm"
        (src_fm / "bare").mkdir(parents=True)
        (src_fm / "bare" / "SKILL.md").write_text(
            "---\nname: bare\ndescription: bare\n---\nbody\n", encoding="utf-8"
        )
        (src_fm / "quoted").mkdir(parents=True)
        (src_fm / "quoted" / "SKILL.md").write_text(
            '---\nname: "quoted"\ndescription: quoted\n---\nbody\n', encoding="utf-8"
        )
        (src_fm / "commented").mkdir(parents=True)
        (src_fm / "commented" / "SKILL.md").write_text(
            "---\nname: 'commented' # keep comment\ndescription: commented\n---\nbody\n",
            encoding="utf-8",
        )
        (src_fm / "noname").mkdir(parents=True)
        (src_fm / "noname" / "SKILL.md").write_text(
            "---\ndescription: no name line\n---\nbody\n", encoding="utf-8"
        )
        prefixed_manifest = json.loads(json.dumps(conflict_manifest))
        prefixed_manifest["providers"][1]["prefix"] = "matt-"
        prefixed_manifest["providers"].append(
            {
                "source": str(src_fm),
                "patterns": ["*"],
                "except": [],
                "full_depth": False,
                "prefix": "matt-",
                "agents": ["agent-a"],
            }
        )
        res = run_sync("apply", manifest_obj=prefixed_manifest)
        assert res.returncode == 0, res.stderr
        assert "from-1" in (dir_a / "tdd" / "SKILL.md").read_text(encoding="utf-8")
        assert "name: matt-tdd" in (dir_a / "matt-tdd" / "SKILL.md").read_text(encoding="utf-8")
        assert "from-2" in (dir_a / "matt-tdd" / "SKILL.md").read_text(encoding="utf-8")
        assert "name: matt-bare\n" in (dir_a / "matt-bare" / "SKILL.md").read_text(encoding="utf-8")
        assert 'name: "matt-quoted"\n' in (dir_a / "matt-quoted" / "SKILL.md").read_text(
            encoding="utf-8"
        )
        assert "name: 'matt-commented' # keep comment\n" in (
            dir_a / "matt-commented" / "SKILL.md"
        ).read_text(encoding="utf-8")
        assert "name: matt-noname\n" in (dir_a / "matt-noname" / "SKILL.md").read_text(
            encoding="utf-8"
        )
        # Upstream sources remain unmodified.
        assert "name: tdd\n" in (src_conflict_2 / "tdd" / "SKILL.md").read_text(encoding="utf-8")
        assert "name: bare\n" in (src_fm / "bare" / "SKILL.md").read_text(encoding="utf-8")
        res = run_sync("list", "--agent", "agent-a", "--json", manifest_obj=prefixed_manifest)
        assert res.returncode == 0, res.stderr
        listed_a = json.loads(res.stdout)[0]["skills"]
        assert "tdd" in listed_a and "matt-tdd" in listed_a, listed_a

        # 4. Cross-skill reference rewriting within and across subpath providers of one repo.
        xref_repo = sandbox / "xref-src"
        (xref_repo / "skills-a" / "skill-a").mkdir(parents=True)
        (xref_repo / "skills-a" / "skill-a" / "SKILL.md").write_text(
            "---\n"
            "name: skill-a\n"
            'description: "Use /skill-b and $skill-b after setup"\n'
            "url: https://example.com/skill-b\n"
            "---\n"
            "Try /skill-b, $skill-b, and [b](../skill-b/SKILL.md).\n"
            'Call the Skill tool with "skill-b".\n'
            'Call the Skill tool twice, for "skill-a" and "skill-b".\n'
            "Use the `skill-b` skill, **skill-b** skill, and skill `skill-b`.\n"
            "Next → **skill-b**, per **skill-b**, via **skill-b**.\n"
            "Keep /handoff, /other-skill, https://example.com/skill-b, /skill-b/<id>,\n"
            "and plain prose: we implement skill-b manually.\n"
            "```\n/skill-b\n```\n",
            encoding="utf-8",
        )
        (xref_repo / "skills-a" / "skill-a" / "GUIDE.md").write_text(
            "Companion guide calls /skill-b and [b](../skill-b/SKILL.md).\n",
            encoding="utf-8",
        )
        make_skill(xref_repo / "skills-b", "skill-b", body="b-v1")
        make_skill(xref_repo / "skills-c", "handoff", body="handoff-plain")
        make_skill(xref_repo / "skills-c", "caller", body="Delegate to /skill-a first.")
        make_skill(xref_repo / "skills-c", "other-skill", body="unselected")

        subprocess.run(["git", "-C", str(xref_repo), "init", "-b", "main"], check=True, env=git_env, capture_output=True)
        subprocess.run(["git", "-C", str(xref_repo), "config", "user.email", "t@example.com"], check=True, env=git_env)
        subprocess.run(["git", "-C", str(xref_repo), "config", "user.name", "t"], check=True, env=git_env)
        subprocess.run(["git", "-C", str(xref_repo), "config", "commit.gpgsign", "false"], check=True, env=git_env)
        subprocess.run(["git", "-C", str(xref_repo), "add", "."], check=True, env=git_env)
        subprocess.run(["git", "-C", str(xref_repo), "commit", "-m", "init"], check=True, env=git_env, capture_output=True)

        env["GIT_CONFIG_COUNT"] = "2"
        env["GIT_CONFIG_KEY_1"] = f"url.{xref_repo.resolve().as_uri()}/.insteadOf"
        env["GIT_CONFIG_VALUE_1"] = "https://github.com/xrefowner/xrefrepo.git"

        xref_manifest = {
            "store": ".local/share/skills-store",
            "agents": [{"name": "agent-a", "dir": ".agent-a/skills", "enabled": True}],
            "external": [],
            "providers": [
                {
                    "source": "xrefowner/xrefrepo/skills-a",
                    "patterns": ["skill-a"],
                    "except": [],
                    "full_depth": False,
                    "prefix": "matt-",
                    "agents": ["agent-a"],
                },
                {
                    "source": "xrefowner/xrefrepo/skills-b",
                    "patterns": ["skill-b"],
                    "except": [],
                    "full_depth": False,
                    "prefix": "matt-",
                    "agents": ["agent-a"],
                },
                {
                    "source": "xrefowner/xrefrepo/skills-c",
                    "patterns": ["handoff", "caller"],
                    "except": [],
                    "full_depth": False,
                    "agents": ["agent-a"],
                },
            ],
        }
        res = run_sync("apply", "--update", manifest_obj=xref_manifest)
        assert res.returncode == 0, res.stderr + res.stdout

        skill_a_md = (dir_a / "matt-skill-a" / "SKILL.md").read_text(encoding="utf-8")
        assert "name: matt-skill-a\n" in skill_a_md, skill_a_md
        assert 'description: "Use /matt-skill-b and $matt-skill-b after setup"' in skill_a_md, skill_a_md
        assert "url: https://example.com/skill-b" in skill_a_md, skill_a_md
        assert "Try /matt-skill-b, $matt-skill-b, and [b](../matt-skill-b/SKILL.md)." in skill_a_md, skill_a_md
        assert 'Call the Skill tool with "matt-skill-b".' in skill_a_md, skill_a_md
        assert 'Call the Skill tool twice, for "matt-skill-a" and "matt-skill-b".' in skill_a_md, skill_a_md
        assert "Use the `matt-skill-b` skill, **matt-skill-b** skill, and skill `matt-skill-b`." in skill_a_md, skill_a_md
        assert "Next → **matt-skill-b**, per **matt-skill-b**, via **matt-skill-b**." in skill_a_md, skill_a_md
        assert "Keep /handoff, /other-skill, https://example.com/skill-b, /skill-b/<id>," in skill_a_md, skill_a_md
        assert "we implement skill-b manually." in skill_a_md, skill_a_md
        assert "```\n/skill-b\n```" in skill_a_md, skill_a_md

        # Relative sibling link resolves on disk inside the materialized bundle.
        linked_sibling = (dir_a / "matt-skill-a").resolve() / "../matt-skill-b/SKILL.md"
        assert linked_sibling.resolve().is_file(), linked_sibling
        guide_md = (dir_a / "matt-skill-a" / "GUIDE.md").read_text(encoding="utf-8")
        assert "Companion guide calls /matt-skill-b and [b](../matt-skill-b/SKILL.md)." in guide_md, guide_md

        # Unprefixed sibling referencing a prefixed skill is materialized & rewritten;
        # unprefixed sibling without matching refs stays a direct symlink into repos/.
        prefixed_store = home.resolve() / ".local/share/skills-store/prefixed"
        repos_store = home.resolve() / ".local/share/skills-store/repos"
        assert (dir_a / "caller").resolve().is_relative_to(prefixed_store)
        assert "Delegate to /matt-skill-a first." in (dir_a / "caller" / "SKILL.md").read_text(
            encoding="utf-8"
        )
        assert (dir_a / "handoff").resolve().is_relative_to(repos_store)

        # 5. Selective update works by both installed name and original name.
        (xref_repo / "skills-a" / "skill-a" / "GUIDE.md").write_text(
            "Updated guide v2 calls /skill-b.\n", encoding="utf-8"
        )
        subprocess.run(["git", "-C", str(xref_repo), "add", "."], check=True, env=git_env)
        subprocess.run(["git", "-C", str(xref_repo), "commit", "-m", "v2"], check=True, env=git_env, capture_output=True)
        res = run_sync("update", "matt-skill-a", manifest_obj=xref_manifest)
        assert res.returncode == 0, res.stderr + res.stdout
        assert "Updated guide v2 calls /matt-skill-b." in (
            dir_a / "matt-skill-a" / "GUIDE.md"
        ).read_text(encoding="utf-8")

        (xref_repo / "skills-a" / "skill-a" / "GUIDE.md").write_text(
            "Updated guide v3 calls /skill-b.\n", encoding="utf-8"
        )
        subprocess.run(["git", "-C", str(xref_repo), "add", "."], check=True, env=git_env)
        subprocess.run(["git", "-C", str(xref_repo), "commit", "-m", "v3"], check=True, env=git_env, capture_output=True)
        res = run_sync("update", "skill-a", manifest_obj=xref_manifest)
        assert res.returncode == 0, res.stderr + res.stdout
        assert "Updated guide v3 calls /matt-skill-b." in (
            dir_a / "matt-skill-a" / "GUIDE.md"
        ).read_text(encoding="utf-8")

        # 6. GC prunes stale bundles from store/prefixed when prefix is removed.
        assert any(prefixed_store.iterdir()), "expected materialized bundle in prefixed store"
        unprefixed_xref = json.loads(json.dumps(xref_manifest))
        del unprefixed_xref["providers"][0]["prefix"]
        del unprefixed_xref["providers"][1]["prefix"]
        res = run_sync("apply", manifest_obj=unprefixed_xref)
        assert res.returncode == 0, res.stderr
        assert (dir_a / "skill-a").resolve().is_relative_to(repos_store)
        assert not any(prefixed_store.iterdir()), f"stale prefixed dirs left: {list(prefixed_store.iterdir())}"

        # 7. Per-skill agent gating via `skill_agents`.
        src_per_skill = sandbox / "src-per-skill"
        make_skill(src_per_skill, "shared-ok", body="shared")
        make_skill(src_per_skill, "handoff", body="handoff-only-a")
        make_skill(src_per_skill, "muted", body="disabled-everywhere")
        make_skill(src_per_skill, "tdd", body="narrowed-tdd")
        src_per_skill_2 = sandbox / "src-per-skill-2"
        make_skill(src_per_skill_2, "tdd", body="other-tdd")
        per_skill_manifest = {
            "store": ".local/share/skills-store",
            "agents": [
                {"name": "agent-a", "dir": ".agent-a/skills", "enabled": True},
                {"name": "agent-b", "dir": ".agent-b/skills", "enabled": True},
            ],
            "external": [],
            "providers": [
                {
                    "source": str(src_per_skill),
                    "patterns": ["*"],
                    "except": [],
                    "full_depth": False,
                    "agents": ["agent-a", "agent-b"],
                    "skill_agents": {
                        "handoff": ["agent-a"],
                        "muted": [],
                        "tdd": ["agent-a"],
                    },
                },
                {
                    "source": str(src_per_skill_2),
                    "patterns": ["tdd"],
                    "except": [],
                    "full_depth": False,
                    "agents": ["agent-b"],
                },
            ],
        }
        res = run_sync("apply", manifest_obj=per_skill_manifest)
        assert res.returncode == 0, res.stderr
        assert (dir_a / "shared-ok").is_symlink() and (dir_b / "shared-ok").is_symlink()
        assert (dir_a / "handoff").is_symlink() and not os.path.lexists(dir_b / "handoff")
        assert not os.path.lexists(dir_a / "muted") and not os.path.lexists(dir_b / "muted")
        assert "narrowed-tdd" in (dir_a / "tdd" / "SKILL.md").read_text(encoding="utf-8")
        assert "other-tdd" in (dir_b / "tdd" / "SKILL.md").read_text(encoding="utf-8")

        make_skill(dir_a, "keep-on-bad-override")
        bad_override = json.loads(json.dumps(per_skill_manifest))
        bad_override["providers"][0]["skill_agents"]["missing"] = ["agent-a"]
        res = run_sync("apply", manifest_obj=bad_override)
        assert res.returncode != 0
        assert "Unknown skill_agents override(s): missing" in res.stderr, res.stderr
        assert (dir_a / "keep-on-bad-override").is_dir(), "cleanup must not run on bad override"
        shutil.rmtree(dir_a / "keep-on-bad-override")
    finally:
        server.shutdown()
        server.server_close()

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

# skills/manifest emits `prefix` only when configured.
prefix_tmpl_ctx = (
    '{{- $_ := set .skills "provider_groups" (dict "test" (list '
    '(dict "name" "a" "source" "o/r" "prefix" "matt-") '
    '(dict "name" "b" "source" "o/r2"))) -}}'
    '{{- $_ := set .skills "agents" (list (dict "name" "pi" "dir" ".pi-test/skills")) -}}'
    '{{- $_ := set .tools "pi" (dict) -}}'
)
rendered_prefix = json.loads(render(manifest_template, prefix=prefix_tmpl_ctx))
by_src = {row["source"]: row for row in rendered_prefix["providers"]}
assert by_src["o/r"]["prefix"] == "matt-", by_src["o/r"]
assert "prefix" not in by_src["o/r2"], by_src["o/r2"]

# skills/manifest emits `skill_agents` intersected with provider agents only when configured.
skill_agents_ctx = (
    '{{- $_ := set .skills "provider_groups" (dict "test" (list '
    '(dict "name" (list "handoff" "only-pi" "all") "source" "o/per" '
    '"when" (dict "disabled" (dict "tool" "codex")) '
    '"skills" (dict "handoff" (dict "disabled" "omp") "only-pi" (dict "enabled" "pi"))) '
    '(dict "name" "plain" "source" "o/plain"))) -}}'
    '{{- $_ := set .skills "agents" (list '
    '(dict "name" "pi" "dir" ".pi-test/skills") '
    '(dict "name" "omp" "dir" ".omp-test/skills") '
    '(dict "name" "codex" "dir" ".codex-test/skills")) -}}'
    '{{- $_ := set .tools "pi" (dict) -}}{{- $_ := set .tools "omp" (dict) -}}{{- $_ := set .tools "codex" (dict) -}}'
)
rendered_sa = json.loads(render(manifest_template, prefix=skill_agents_ctx))
sa_by_src = {row["source"]: row for row in rendered_sa["providers"]}
assert sa_by_src["o/per"]["agents"] == ["pi", "omp"], sa_by_src["o/per"]
assert sa_by_src["o/per"]["skill_agents"] == {
    "handoff": ["pi"],
    "only-pi": ["pi"],
}, sa_by_src["o/per"]
assert "skill_agents" not in sa_by_src["o/plain"], sa_by_src["o/plain"]

# Live manifest merges mattpocock productivity using per-skill gating for handoff.
matt_rows = [p for p in live_manifest["providers"] if p["source"].startswith("mattpocock/")]
assert len(matt_rows) == 2, matt_rows
matt_by_src = {p["source"]: p for p in matt_rows}
assert matt_by_src["mattpocock/skills/skills/productivity"]["patterns"] == [
    "grill-me",
    "grilling",
    "handoff",
    "to-questionnaire",
], matt_rows
assert "omp" not in matt_by_src["mattpocock/skills/skills/productivity"]["skill_agents"]["handoff"]
enabled_agents = {agent["name"] for agent in live_manifest["agents"] if agent["enabled"]}
if "omp" in enabled_agents:
    assert "omp" in matt_by_src["mattpocock/skills/skills/productivity"]["agents"]
else:
    assert matt_by_src["mattpocock/skills/skills/productivity"]["agents"]

print(
    "ok skills: private store, per-agent isolation, legacy cleanup, snapshots, prefixing, conflicts, selective update and contracts"
)
