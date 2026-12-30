#!/usr/bin/env python3
"""Check the Kiri migration without launching the installed app."""

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from _testlib import render

root = Path(sys.argv[1]).resolve()
template = (root / "home/.chezmoiscripts/run_onchange_after_101_setup-tools.py.tmpl").read_text()
mac = '{{- $_ := set .chezmoi "os" "darwin" -}}'
personal = mac + '{{- $_ := set . "host_env" "personal" -}}'


def setup(prefix, **env):
    return render(
        root, template, prefix=prefix + '{{- $_ := set . "tools" (pick .tools "kiri") -}}',
        env={"CI": "false", "GITHUB_ACTIONS": "false", **env},
    )


assert not setup(mac + '{{- $_ := set . "host_env" "aa" -}}').strip()
assert not setup(personal + '{{- $_ := set .chezmoi "os" "linux" -}}').strip()
assert not setup(personal, CI="true").strip()

with tempfile.TemporaryDirectory() as tmp:
    home = Path(tmp)
    script = setup(personal)
    apps = home / "Test Applications"
    cli = apps / "Kiri.app/Contents/MacOS/kiri"
    log = home / "args"

    def run(expected=0, **extra):
        log.unlink(missing_ok=True)
        result = subprocess.run(
            [sys.executable, "-c", script], text=True, capture_output=True, check=False,
            env={"HOME": tmp, "PATH": "", "KIRI_APPLICATIONS_DIR": str(apps), **extra},
        )
        assert result.returncode == expected, result.stderr
        assert "Traceback" not in result.stderr
        return log.read_text().splitlines() if log.exists() else []

    assert not run(expected=1)
    cli.parent.mkdir(parents=True)
    cli.write_text('#!/bin/sh\nprintf "%s\\n" "$@" > "$HOME/args"\nexit "${STATUS:-0}"\n')
    cli.chmod(0o755)
    args = ["setup", "--no-profiles", "--no-domains"]
    assert run() == args
    config = home / ".docker/config.json"
    config.parent.mkdir()
    config.write_text("{")
    assert not run(expected=1)
    config.write_text('{"currentContext":"orbstack"}')
    assert run(expected=1, STATUS="7") == [*args, "--use"]
    assert run() == [*args, "--use"]
    other = home / "other docker config"
    other.mkdir()
    (other / "config.json").write_text('{"currentContext":"remote"}')
    assert run(DOCKER_CONFIG=str(other)) == args
    fallback = home / "Applications/Kiri.app/Contents/MacOS/kiri"
    fallback.parent.mkdir(parents=True)
    fallback.write_text("#!/bin/sh\nexit 8\n")
    fallback.chmod(0o755)
    assert run() == [*args, "--use"]
    cli.replace(fallback)
    assert run() == [*args, "--use"]
    (home / "Applications/OrbStack.app").mkdir()
    assert run() == args

    # An inherited Docker must win even after login re-prepends the static paths.
    zsh = render(root, '{{ includeTemplate "environment/zsh-static" . }}', prefix=personal)
    paths = subprocess.check_output(
        [shutil.which("zsh"), "-f", "-c", zsh + '\npath=("${dotfiles_static_path[@]}" "${path[@]}")\nprint -rl -- $path'],
        text=True, env={"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": tmp},
    ).splitlines()
    assert paths[-1].endswith("/.kiri/bin") and paths.count(paths[-1]) == 1, paths
    assert paths.index("/usr/local/bin") < len(paths) - 1

print("ok Kiri setup: context migration, retry and Docker CLI priority")
