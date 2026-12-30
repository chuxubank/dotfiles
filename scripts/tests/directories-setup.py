#!/usr/bin/env python3
"""Offline checks for early directory setup rendering and mkdir behavior."""

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from _testlib import render

root = Path(sys.argv[1]).resolve()
template = (
    root / "home/.chezmoiscripts/run_onchange_before_010_00_setup-directories.sh.tmpl"
).read_text()


def go_template_str(value):
    return value.replace("\\", "\\\\").replace('"', '\\"')


def render_script(host_env, home_dir, nutstore_rel="Nutstore"):
    prefix = (
        '{{- $_ := set . "host_env" "'
        + go_template_str(host_env)
        + '" -}}'
        '{{- $_ := set .chezmoi "homeDir" "'
        + go_template_str(str(home_dir))
        + '" -}}'
        '{{- $_ := set (index .path "data") "nutstore" "'
        + go_template_str(nutstore_rel)
        + '" -}}'
    )
    return render(root, template, prefix=prefix)


def run_script(script_text, home):
    script_path = home / "setup-directories.sh"
    script_path.write_text(script_text)
    script_path.chmod(0o755)
    return subprocess.run(
        ["zsh", str(script_path)],
        text=True,
        capture_output=True,
        check=False,
        env={"HOME": str(home), "PATH": "/usr/bin:/bin"},
    ), script_path


with tempfile.TemporaryDirectory() as tmp:
    home = Path(tmp)
    ci = render_script("ci", home)
    assert not ci.strip(), "CI should render no script"

    personal = render_script("personal", home)
    assert personal.strip()
    assert "#!/usr/bin/env zsh" in personal
    assert "Nutstore" in personal
    assert "mkdir -p" in personal
    nut_path = str(home / "Nutstore")
    assert nut_path in personal
    assert "label='Nutstore'" in personal

    nut = home / "Nutstore"
    assert not nut.exists()
    ok, script_path = run_script(personal, home)
    assert ok.returncode == 0, ok.stderr
    assert nut.is_dir()
    assert "✅ Nutstore dir created." in ok.stdout
    assert "dir exists." not in ok.stdout

    ok2, _ = run_script(personal, home)
    assert ok2.returncode == 0, ok2.stderr
    assert "✅ Nutstore dir exists." in ok2.stdout
    assert "dir created." not in ok2.stdout

    syntax = subprocess.run(
        ["zsh", "-n", str(script_path)], capture_output=True, text=True, check=False
    )
    assert syntax.returncode == 0, syntax.stderr

    nut.chmod(0o700)
    shutil.rmtree(nut)
    nut.write_text("not a directory\n")
    fail, _ = run_script(personal, home)
    assert fail.returncode != 0, "mkdir when path is a file should fail"

    weird = "Nut ' $ store"
    spaced = render_script("personal", home, weird)
    target_dir = home / weird
    escaped = str(target_dir).replace("'", "'\\''")
    assert f"target='{escaped}'" in spaced
    ok3, _ = run_script(spaced, home)
    assert ok3.returncode == 0, ok3.stderr
    assert target_dir.is_dir()
    assert "✅ Nutstore dir created." in ok3.stdout
    assert not (home / "Nut").exists()

print("ok directories setup")
