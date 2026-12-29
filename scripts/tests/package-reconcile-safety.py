#!/usr/bin/env python3
"""Failed installation/inventory never authorizes package cleanup."""

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from _testlib import render

root = Path(sys.argv[1]).resolve()
scripts = root / "home/.chezmoiscripts"
zsh = shutil.which("zsh")
prefix = '{{- $_ := set . "host_env" "personal" -}}{{- $_ := set .chezmoi "os" "linux" -}}'

with tempfile.TemporaryDirectory() as tmp:
    sandbox = Path(tmp)
    home = sandbox / "home"
    home.mkdir()
    bins = sandbox / "bin"
    bins.mkdir()
    env = {**os.environ, "HOME": str(home), "PATH": f"{bins}:/usr/bin:/bin"}
    log = sandbox / "calls"
    env["MOCK_LOG"] = str(log)

    def stub(name, body):
        path = bins / name
        path.write_text("#!/bin/sh\n" + body)
        path.chmod(0o755)

    def run(shell, code, extra=None):
        script = sandbox / "test-script"
        script.write_text(code)
        subprocess.run([shell, "-n", str(script)], check=True)
        log.write_text("")
        result = subprocess.run(
            [shell, str(script)], env={**env, **(extra or {})},
            capture_output=True, text=True, check=False,
        )
        return result, log.read_text()

    stub("remove-mock", 'echo "remove $*" >> "$MOCK_LOG"\n')
    helper = render(root, '{{ includeTemplate "script/reconcile" }}')
    for failed in ("true", "false"):
        result, calls = run(zsh, helper + f"""
cleanup_enabled=true
had_errors={failed}
installed=(new old)
declared=(new)
remove_undeclared cleanup_enabled installed declared tool remove-mock
$had_errors && exit 1
exit 0
""")
        assert result.returncode == int(failed == "true"), result.stderr
        assert calls == ("" if failed == "true" else "remove old\n"), calls

    # The shared open-world cleanup function is used by apt, pacman, Termux,
    # and Windows managers. Verify both state and removal callbacks.
    # Provide a stub apt-get so the linux branch renders on macOS and non-apt hosts.
    render_bins = sandbox / "render-bin"
    render_bins.mkdir()
    apt_stub = render_bins / "apt-get"
    apt_stub.write_text("#!/bin/sh\nexit 0\n")
    apt_stub.chmod(0o755)
    render_env = {"PATH": f"{render_bins}{os.pathsep}{os.environ.get('PATH', '')}"}
    install = render(
        root,
        (scripts / "run_onchange_before_000_install-packages.sh.tmpl").read_text(),
        prefix=prefix,
        env=render_env,
    )
    start = install.index("stale_managed()")
    end = install.index("\n}", install.index("sync_open_packages()")) + 2
    functions = install[start:end]
    state = sandbox / "state"
    for failed in ("true", "false"):
        state.write_text("old\n")
        result, calls = run("/bin/sh", functions + f"""
had_errors={failed}
_desired=new
_all=new
sync_open_packages "{state}" "package" remove-mock
[ "$had_errors" = true ] && exit 1
exit 0
""")
        assert result.returncode == int(failed == "true"), result.stderr
        assert calls == ("" if failed == "true" else "remove old\n"), calls
        assert state.read_text() == ("old\n" if failed == "true" else "new\n")

    # Stub every operation that could contact a service, install or remove.
    sdk_script = render(root, (scripts / "run_onchange_after_100_setup-sdkman.sh.tmpl").read_text(), prefix=prefix)
    stub("curl", 'echo "curl" >> "$MOCK_LOG"; exit 99\n')
    stub("rm", 'echo "rm $*" >> "$MOCK_LOG"; exit 99\n')
    partial = home / "partial"
    partial.mkdir()
    sentinel = partial / "keep"
    sentinel.write_text("user data")
    alias = home / "alias"
    alias.symlink_to(home, target_is_directory=True)
    for value in (str(home), str(home) + "/", str(home) + "/.", "/", "//", str(alias) + "/", str(partial)):
        result, calls = run(zsh, sdk_script, {"SDKMAN_DIR": value})
        assert result.returncode != 0 and not calls, (value, result.stdout, result.stderr, calls)
        assert sentinel.read_text() == "user data"
    sdkdir = home / "managed"
    (sdkdir / "bin").mkdir(parents=True)
    (sdkdir / "bin/sdkman-init.sh").write_text(
        'sdk() { echo "sdk $*" >> "$MOCK_LOG"; '
        'if [[ $1 == install ]]; then return "$INSTALL_STATUS"; fi; return 0; }\n'
    )
    (sdkdir / "candidates/legacy/1").mkdir(parents=True)
    for status in ("0", "1"):
        result, calls = run(zsh, sdk_script, {"SDKMAN_DIR": str(sdkdir), "INSTALL_STATUS": status})
        assert result.returncode == int(status), result.stderr + result.stdout
        assert ("sdk uninstall legacy 1" in calls) == (status == "0"), calls

    # First apply writes the managed config before SDKMAN exists. Simulate
    # the upstream installer appending defaults; preserve the exact config
    # even if installation fails.
    stub("rm", 'if [ "$1" = "-f" ]; then /bin/rm "$@"; else echo "rm $*" >> "$MOCK_LOG"; exit 99; fi\n')
    stub("curl", """echo curl >> "$MOCK_LOG"
cat <<'MOCK'
mkdir -p "$SDKMAN_DIR/bin" "$SDKMAN_DIR/candidates"
printf 'extra-defaults\\n' >> "$SDKMAN_DIR/etc/config"
if [ "$INSTALLER_STATUS" != 0 ]; then exit 1; fi
printf 'sdk() { return 0; }\\n' > "$SDKMAN_DIR/bin/sdkman-init.sh"
MOCK
""")
    for status in ("0", "1"):
        fresh = home / f"fresh-{status}"
        (fresh / "etc").mkdir(parents=True)
        config = fresh / "etc/config"
        config.write_bytes(b"sdkman_auto_answer=true\n")
        result, calls = run(zsh, sdk_script, {"SDKMAN_DIR": str(fresh), "INSTALLER_STATUS": status})
        assert result.returncode == int(status), result.stderr + result.stdout
        assert config.read_bytes() == b"sdkman_auto_answer=true\n"
        assert calls == "curl\n", calls
    stub("rm", 'echo "rm $*" >> "$MOCK_LOG"; exit 99\n')

    bun_script = render(root, (scripts / "run_onchange_after_100_setup-bun.sh.tmpl").read_text(), prefix=prefix)
    global_dir = home / ".bun/install/global"
    global_dir.mkdir(parents=True)
    (global_dir / "package.json").write_text('{"dependencies":{"old-tool":"1"}}')
    (global_dir / "bun.lock").write_text('    "kept-tool": ["kept-tool@1"],\n')
    (global_dir / "node_modules/old-tool").mkdir(parents=True)
    stub("bun", 'echo "bun $*" >> "$MOCK_LOG"\n'
         'case "$1" in add) exit "$INSTALL_STATUS";; remove) exit "$REMOVE_STATUS";; esac\n')
    stub("openspec", "exit 0\n")
    for install_status, remove_status in (("1", "0"), ("0", "1")):
        result, calls = run(zsh, bun_script, {"INSTALL_STATUS": install_status, "REMOVE_STATUS": remove_status})
        assert result.returncode != 0, result.stdout + result.stderr
        assert ("bun remove" in calls) == (install_status == "0"), calls
        assert "rm " not in calls, calls

    for name in ("rust", "go", "bun", "uv"):
        for platform in ("linux", "darwin"):
            case = prefix.replace('"linux"', f'"{platform}"')
            script = render(root, (scripts / f"run_onchange_after_100_setup-{name}.sh.tmpl").read_text(), prefix=case)
            path = sandbox / "syntax"
            path.write_text(script)
            subprocess.run([zsh, "-n", str(path)], check=True)

print("ok package reconciliation: failure gates, state preservation, SDKMAN directory guard")
