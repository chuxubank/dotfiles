#!/usr/bin/env python3
"""Offline checks for shared workspace-repo scanning and agy trustedWorkspaces."""

import json
import sys
import tempfile
from pathlib import Path

from _testlib import render

root = Path(sys.argv[1])
agy_template = (
    root / "home/dot_gemini/antigravity-cli/modify_private_settings.json"
).read_text(encoding="utf-8")


def q(value):
    return json.dumps(value)


def make_prefix(home_dir, working_tree, personal, workspace, stdin=""):
    return (
        f"{{{{- $_ := set .chezmoi \"homeDir\" {q(str(home_dir))} -}}}}\n"
        f"{{{{- $_ := set .chezmoi \"workingTree\" {q(str(working_tree))} -}}}}\n"
        f"{{{{- $_ := set .chezmoi \"stdin\" ({q(stdin)}) -}}}}\n"
        f"{{{{- $_ := set .path \"personal\" ({q(json.dumps(personal))} | fromJson) -}}}}\n"
        f"{{{{- $_ := set .path \"workspace\" ({q(json.dumps(workspace))} | fromJson) -}}}}\n"
    )


with tempfile.TemporaryDirectory() as tmp:
    # Resolve macOS /var -> /private/var symlink for consistent paths.
    fake_home = Path(tmp).resolve() / "home"
    working_tree = fake_home / ".local/share/chezmoi"
    ws_dir = fake_home / "Developer/Work"
    repo_a = ws_dir / "repo-a"
    worktree_x = ws_dir / "repo-a.feat-x"
    plain_dir = ws_dir / "plain-dir"
    missing_ws = "Developer/Missing"

    (repo_a / ".git").mkdir(parents=True)
    worktree_x.mkdir(parents=True)
    (worktree_x / ".git").write_text("gitdir: /tmp/repo-a/.git/worktrees/feat-x\n", encoding="utf-8")
    plain_dir.mkdir(parents=True)

    personal = {
        "pass": ".password-store",
        "notes": "Developer/Personal/notes",
        "proxy": "Developer/Personal/proxy",
    }
    workspace = {
        "work": "Developer/Work",
        "missing": missing_ws,
    }

    expected_roots = sorted({
        str(working_tree),
        str(fake_home / "Developer/Personal/notes"),
        str(fake_home / "Developer/Personal/proxy"),
        str(ws_dir),
        str(fake_home / missing_ws),
    })
    expected_repos = sorted([str(repo_a), str(worktree_x)])
    expected_managed = sorted(set(expected_roots + expected_repos))

    # 1. Fresh stdin on agy modify_private_settings.json.
    fresh_out = render(
        root,
        agy_template,
        prefix=make_prefix(fake_home, working_tree, personal, workspace, stdin=""),
    )
    fresh = json.loads(fresh_out)
    assert fresh["title"] == {
        "type": "command",
        "command": str(fake_home / ".gemini/antigravity-cli/title.sh"),
    }, fresh["title"]
    assert fresh["usageIndicators"] == ["context", "quota", "reset"], fresh["usageIndicators"]
    assert fresh["queuedMessages"] == "send-immediately", fresh["queuedMessages"]
    assert "statusLine" not in fresh, fresh
    tw = fresh["trustedWorkspaces"]
    assert tw == expected_managed, (tw, expected_managed)
    assert str(fake_home) not in tw, tw
    assert str(fake_home / ".password-store") not in tw, tw
    assert str(plain_dir) not in tw, tw
    assert str(repo_a) in tw and str(worktree_x) in tw, tw

    # 2. Existing stdin preserves unrelated keys, order, and deduplicates.
    existing = json.dumps({
        "model": "Orchestrator (Neon)",
        "permissions": {"allow": ["command(rg)"]},
        "usageIndicators": [],
        "trustedWorkspaces": [
            str(fake_home),
            "/tmp/ad-hoc",
            "/tmp/ad-hoc",
            str(working_tree),
        ],
    })
    merged_out = render(
        root,
        agy_template,
        prefix=make_prefix(fake_home, working_tree, personal, workspace, stdin=existing),
    )
    merged = json.loads(merged_out)
    assert merged["model"] == "Orchestrator (Neon)", merged
    assert merged["permissions"] == {"allow": ["command(rg)"]}, merged
    assert merged["usageIndicators"] == ["context", "quota", "reset"], merged["usageIndicators"]
    assert merged["queuedMessages"] == "send-immediately", merged["queuedMessages"]
    assert "statusLine" not in merged, merged
    head = [str(fake_home), "/tmp/ad-hoc", str(working_tree)]
    expected_merged = head + [p for p in expected_managed if p not in head]
    assert merged["trustedWorkspaces"] == expected_merged, (
        merged["trustedWorkspaces"],
        expected_merged,
    )

    # 3. Idempotency: re-rendering with merged output produces identical text.
    second_out = render(
        root,
        agy_template,
        prefix=make_prefix(fake_home, working_tree, personal, workspace, stdin=merged_out),
    )
    assert second_out == merged_out, (second_out, merged_out)

    # 4. trust/workspace-repos directly (both present and non-existent workspaces).
    repos_out = render(
        root,
        '{{ includeTemplate "trust/workspace-repos" . }}',
        prefix=make_prefix(fake_home, working_tree, personal, workspace),
    )
    assert json.loads(repos_out) == expected_repos, (repos_out, expected_repos)

    missing_only_out = render(
        root,
        '{{ includeTemplate "trust/workspace-repos" . }}',
        prefix=make_prefix(fake_home, working_tree, personal, {"missing": missing_ws}),
    )
    assert json.loads(missing_only_out) == [], missing_only_out

    # 5. Keybindings: Enter stays protected; Alt+Enter queues; other chords survive.
    keys_template = (
        root / "home/dot_gemini/antigravity-cli/modify_private_keybindings.json"
    ).read_text(encoding="utf-8")
    keys_existing = json.dumps({"cli.clear_screen": ["ctrl+l"], "prompt.insert_newline": ["alt+enter"]})
    keys_out = render(
        root,
        keys_template,
        prefix=make_prefix(fake_home, working_tree, personal, workspace, stdin=keys_existing),
    )
    keys = json.loads(keys_out)
    assert keys["prompt.submit_alternate"] == ["alt+enter"], keys
    assert keys["prompt.insert_newline"] == ["shift+enter", "ctrl+j"], keys
    assert keys["cli.clear_screen"] == ["ctrl+l"], keys
    assert "cli.enter" not in keys, keys

print("ok trust-configs")
