#!/usr/bin/env python3
"""Shared Android SDK pruning must opt in and fail closed."""

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from _testlib import render

root = Path(sys.argv[1]).resolve()
template = (
    root / "home/.chezmoiscripts/run_onchange_after_100_setup-android-sdk.sh.tmpl"
).read_text()
prefix = (
    '{{- $_ := set . "host_env" "personal" -}}'
    '{{- $_ := set .chezmoi "os" "darwin" -}}'
)
zsh = shutil.which("zsh")

INSTALLED = """\
Installed packages:
  build-tools/37.0.0     37.0.0
  platform-tools         37.0.1
  platforms/android-37.0 1
  platforms;android-34   3.0 -> 3.1
Available packages:
  emulator               33.1.24
  build-tools/34.0.0     34.0.0
"""


with tempfile.TemporaryDirectory() as tmp:
    sandbox = Path(tmp)
    bins = sandbox / "bin"
    bins.mkdir()
    android = bins / "android"
    android.write_text(
        "#!/bin/sh\n"
        'printf "%s\\n" "$*" >> "$MOCK_LOG"\n'
        'case "$1 $2" in\n'
        '  "sdk install") exit "$MOCK_INSTALL_STATUS" ;;\n'
        '  "sdk list") cat "$MOCK_LIST"; exit "$MOCK_LIST_STATUS" ;;\n'
        '  "sdk remove") exit "$MOCK_REMOVE_STATUS" ;;\n'
        '  *) exit 99 ;;\n'
        "esac\n"
    )
    android.chmod(0o755)

    scripts = {}
    for prune in (False, True):
        script = sandbox / f"setup-{prune}.zsh"
        override = '{{- $_ := set .policies "prune_android_sdk" true -}}' if prune else ""
        script.write_text(render(root, template, prefix=prefix + override))
        assert f"cleanup_enabled={str(prune).lower()}\n" in script.read_text()
        subprocess.run([zsh, "-n", str(script)], check=True)
        scripts[prune] = script

    def run(
        prune=True, listing=INSTALLED, install_status=0, list_status=0,
        remove_status=0, expected_status=0,
    ):
        with tempfile.TemporaryDirectory(dir=sandbox) as tmp_case:
            case = Path(tmp_case)
            home = case / "home"
            sdk = home / "sdk"
            (sdk / "platforms/android-37.0").mkdir(parents=True)
            listed = case / "list.txt"
            listed.write_text(listing)
            log = case / "calls.log"
            log.write_text("")
            result = subprocess.run(
                [zsh, "-f", str(scripts[prune])],
                env={
                    **os.environ,
                    "HOME": str(home),
                    "ANDROID_HOME": str(sdk),
                    "PATH": f"{bins}{os.pathsep}/bin{os.pathsep}/usr/bin",
                    "MOCK_LOG": str(log),
                    "MOCK_LIST": str(listed),
                    "MOCK_INSTALL_STATUS": str(install_status),
                    "MOCK_LIST_STATUS": str(list_status),
                    "MOCK_REMOVE_STATUS": str(remove_status),
                },
                text=True, capture_output=True, check=False,
            )
            assert result.returncode == expected_status, result.stdout + result.stderr
            calls = log.read_text().splitlines()
            assert calls[0] == (
                "sdk install build-tools;37.0.0 platform-tools "
                f"platforms;android-37.0 --sdk={sdk}"
            ), calls
            if install_status == 0:
                assert (sdk / "platforms/android-37").readlink() == Path("android-37.0")
            return [line.split(" --sdk=")[0] for line in calls[1:]]

    assert run(prune=False) == []
    assert run(install_status=1, expected_status=1) == []
    assert run(list_status=1, expected_status=1) == ["sdk list"]
    assert run(listing=INSTALLED.replace("Installed packages:\n", ""), expected_status=1) == ["sdk list"]
    assert run(listing=INSTALLED.replace("  platforms/android-37.0 1\n", ""), expected_status=1) == ["sdk list"]
    assert run() == ["sdk list", "sdk remove platforms;android-34"]
    assert run(remove_status=1, expected_status=1) == ["sdk list", "sdk remove platforms;android-34"]

print("ok android sdk setup: opt-in prune, verified installed inventory, failure paths")
