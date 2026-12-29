#!/usr/bin/env python3
"""Exercise Vicinae macOS first-run onboarding script with offline stubs."""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

from _testlib import render

root = Path(sys.argv[1]).resolve()
script_path = root / "home/.chezmoiscripts/darwin/run_after_220_onboard-vicinae.sh.tmpl"
template = script_path.read_text(encoding="utf-8")


def render_for(os_name, *, host_env="personal", device_type="laptop"):
    prefix = (
        f'{{{{- $_ := set .chezmoi "os" "{os_name}" -}}}}'
        f'{{{{- $_ := set . "host_env" "{host_env}" -}}}}'
        f'{{{{- $_ := set . "device_type" "{device_type}" -}}}}'
    )
    return render(root, template, prefix=prefix)


darwin_script = render_for("darwin")
assert darwin_script.startswith("#!/bin/sh\n"), darwin_script
assert render_for("darwin", device_type="desktop").startswith("#!/bin/sh\n")
assert render_for("darwin", host_env="ci").strip() == ""
assert render_for("darwin", device_type="server").strip() == ""
assert render_for("linux").strip() == ""
assert render_for("windows").strip() == ""

with tempfile.TemporaryDirectory() as tmp:
    sandbox = Path(tmp)
    script = sandbox / "onboard-vicinae.sh"
    script.write_text(darwin_script, encoding="utf-8")
    subprocess.run(["/bin/sh", "-n", str(script)], check=True)

    bins = sandbox / "bin"
    bins.mkdir()

    def executable(name, body):
        path = bins / name
        path.write_text("#!/bin/sh\n" + body, encoding="utf-8")
        path.chmod(0o755)

    executable("id", 'printf "%s\\n" "${MOCK_UID:-501}"\n')
    executable(
        "pgrep",
        'printf "pgrep %s\\n" "$*" >> "$MOCK_LOG"\n'
        'case "$*" in\n'
        '  "-qx Vicinae") exit "${MOCK_VICINAE_RUNNING:-1}" ;;\n'
        '  "-qx WindowServer") exit "${MOCK_WINDOWSERVER:-0}" ;;\n'
        '  *) exit 99 ;;\n'
        "esac\n",
    )
    executable(
        "launchctl",
        'printf "launchctl %s\\n" "$*" >> "$MOCK_LOG"\n'
        '[ "$1" = "print" ] && [ "$2" = "gui/${MOCK_UID:-501}" ] || exit 98\n'
        'exit "${MOCK_GUI_DOMAIN:-0}"\n',
    )
    executable(
        "open",
        'printf "open %s\\n" "$*" >> "$MOCK_LOG"\n'
        'exit "${MOCK_OPEN_STATUS:-0}"\n',
    )

    def run_case(
        name,
        *,
        onboarded=False,
        app_exists=True,
        expected=0,
        extra_env=None,
    ):
        case_dir = sandbox / name
        home = case_dir / "home"
        home.mkdir(parents=True)
        if onboarded:
            state = home / ".local/state/vicinae/onboarding.json"
            state.parent.mkdir(parents=True)
            state.write_text("{}\n", encoding="utf-8")
        app = case_dir / "Vicinae.app"
        if app_exists:
            app.mkdir(parents=True)
        log = case_dir / "calls.log"
        env = {
            "HOME": str(home),
            "PATH": str(bins),
            "MOCK_LOG": str(log),
            "VICINAE_APP": str(app),
        }
        if extra_env:
            env.update(extra_env)
        result = subprocess.run(
            ["/bin/sh", str(script)],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode == expected, (
            name,
            result.returncode,
            result.stdout,
            result.stderr,
        )
        calls = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
        return app, calls, result.stdout, result.stderr

    # CI env skips immediately without probing processes or launching anything.
    for var, val in (("CI", "true"), ("CI", "1"), ("GITHUB_ACTIONS", "true")):
        _, calls, _, _ = run_case(f"ci-{var}-{val}", extra_env={var: val})
        assert calls == [], (var, val, calls)

    # Already onboarded skips even if XDG_STATE_HOME points elsewhere.
    _, calls, _, _ = run_case(
        "already-onboarded",
        onboarded=True,
        extra_env={"XDG_STATE_HOME": str(sandbox / "other-state")},
    )
    assert calls == [], calls

    # Missing app bundle skips cleanly with a stderr notice.
    _, calls, _, stderr = run_case("missing-app", app_exists=False)
    assert calls == [], calls
    assert "Vicinae.app not found" in stderr, stderr

    # Already running Vicinae is not re-launched.
    _, calls, _, _ = run_case(
        "already-running", extra_env={"MOCK_VICINAE_RUNNING": "0"}
    )
    assert calls == ["pgrep -qx Vicinae"], calls

    # No WindowServer or no Aqua gui domain prints a reminder and exits 0.
    _, calls, _, stderr = run_case(
        "no-windowserver", extra_env={"MOCK_WINDOWSERVER": "1"}
    )
    assert not any(c.startswith("open ") for c in calls), calls
    assert "first-run onboarding" in stderr, stderr

    _, calls, _, stderr = run_case(
        "no-gui-domain", extra_env={"MOCK_GUI_DOMAIN": "1"}
    )
    assert not any(c.startswith("open ") for c in calls), calls
    assert "first-run onboarding" in stderr, stderr

    # Active desktop session without onboarding.json launches Vicinae.app.
    app, calls, stdout, _ = run_case("launch-success")
    assert f"open -a {app}" in calls, calls
    assert "Launch Vicinae for first-run onboarding" in stdout, stdout

    # Failed open propagates non-zero exit status.
    app, calls, _, stderr = run_case(
        "launch-failure", expected=1, extra_env={"MOCK_OPEN_STATUS": "1"}
    )
    assert f"open -a {app}" in calls, calls
    assert "Could not launch Vicinae for onboarding" in stderr, stderr

print("ok Vicinae macOS onboarding: gating, state check, session guard, and launch paths")
