#!/usr/bin/env python3
"""Offline unit and integration tests for menu-pick and real-time script pickers."""

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

root = Path(sys.argv[1]).resolve()
menu_pick_src = root / "home/bin/executable_menu-pick"
compress_pdf_src = root / "home/dot_local/share/scripts/executable_compress-pdf"
adb_wifi_src = root / "home/dot_local/share/scripts/executable_adb-wifi"


def write_exec(path: Path, body: str) -> None:
    path.write_text(body, encoding="utf-8")
    path.chmod(0o755)


def make_base_env(bindir: Path, **extra: str) -> dict[str, str]:
    sys_dirs = [d for d in ("/usr/bin", "/bin", "/usr/sbin", "/sbin") if Path(d).is_dir()]
    zsh_bin = shutil.which("zsh")
    if zsh_bin:
        zsh_dir = str(Path(zsh_bin).parent)
        if zsh_dir not in sys_dirs:
            sys_dirs.append(zsh_dir)
    env = {
        "HOME": str(bindir.parent),
        "PATH": ":".join([str(bindir), *sys_dirs]),
        "TMPDIR": str(bindir.parent),
    }
    env.update(extra)
    return env


def test_menu_pick_gui_select() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        bindir = base / "bin"
        bindir.mkdir()
        record = base / "vicinae-call.json"
        write_exec(
            bindir / "vicinae",
            f"""#!{sys.executable}
import json, sys
from pathlib import Path
Path({str(record)!r}).write_text(json.dumps({{
    "argv": sys.argv[1:],
    "stdin": sys.stdin.read(),
}}), encoding="utf-8")
sys.stdout.write("1\\n")
""",
        )
        res = subprocess.run(
            [
                "zsh",
                str(menu_pick_src),
                "--gui",
                "--title",
                "Test Title",
                "--placeholder",
                "Pick one",
            ],
            input="Alpha\tfirst\nBeta\tsecond\nGamma\tthird\n",
            text=True,
            capture_output=True,
            env=make_base_env(bindir),
            check=False,
        )
        assert res.returncode == 0, res.stderr
        assert res.stdout == "second\n", repr(res.stdout)
        call = json.loads(record.read_text(encoding="utf-8"))
        assert call["argv"] == [
            "dmenu",
            "--no-quick-look",
            "--format",
            "index",
            "--navigation-title",
            "Test Title",
            "--placeholder",
            "Pick one",
        ], call["argv"]
        assert call["stdin"] == "Alpha\nBeta\nGamma\n", repr(call["stdin"])


def test_menu_pick_gui_cancel() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        bindir = Path(tmp) / "bin"
        bindir.mkdir()
        write_exec(bindir / "vicinae", "#!/bin/sh\nexit 1\n")
        res = subprocess.run(
            ["zsh", str(menu_pick_src), "--gui"],
            input="Alpha\tfirst\nBeta\tsecond\n",
            text=True,
            capture_output=True,
            env=make_base_env(bindir),
            check=False,
        )
        assert res.returncode == 130, (res.returncode, res.stderr)
        assert res.stdout == "", repr(res.stdout)


def test_menu_pick_gui_error() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        bindir = Path(tmp) / "bin"
        bindir.mkdir()
        write_exec(
            bindir / "vicinae",
            "#!/bin/sh\necho 'Failed to invoke dmenu: server unreachable' >&2\nexit 1\n",
        )
        res = subprocess.run(
            ["zsh", str(menu_pick_src), "--gui"],
            input="Alpha\tfirst\nBeta\tsecond\n",
            text=True,
            capture_output=True,
            env=make_base_env(bindir),
            check=False,
        )
        assert res.returncode == 2, (res.returncode, res.stderr)
        assert res.stdout == "", repr(res.stdout)


def test_menu_pick_gui_missing() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        bindir = Path(tmp) / "bin"
        bindir.mkdir()
        res = subprocess.run(
            ["zsh", str(menu_pick_src), "--gui"],
            input="Alpha\tfirst\n",
            text=True,
            capture_output=True,
            env=make_base_env(bindir),
            check=False,
        )
        assert res.returncode == 2, (res.returncode, res.stderr)
        assert res.stdout == "", repr(res.stdout)


def test_menu_pick_tty() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        bindir = base / "bin"
        bindir.mkdir()
        tty_file = base / "tty"
        tty_file.write_text("bad\n2\n", encoding="utf-8")
        res = subprocess.run(
            ["zsh", str(menu_pick_src), "--tty", "--title", "Devices"],
            input="One\tfirst\nTwo\tsecond\n",
            text=True,
            capture_output=True,
            env=make_base_env(bindir, MENU_PICK_TTY=str(tty_file)),
            check=False,
        )
        assert res.returncode == 0, res.stderr
        assert res.stdout == "second\n", repr(res.stdout)
        assert "Invalid selection, try again." in res.stderr, repr(res.stderr)

        tty_file.write_text("", encoding="utf-8")
        res_eof = subprocess.run(
            ["zsh", str(menu_pick_src), "--tty"],
            input="One\tfirst\nTwo\tsecond\n",
            text=True,
            capture_output=True,
            env=make_base_env(bindir, MENU_PICK_TTY=str(tty_file)),
            check=False,
        )
        assert res_eof.returncode == 130, (res_eof.returncode, res_eof.stderr)
        assert res_eof.stdout == "", repr(res_eof.stdout)


def test_compress_pdf_picker() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        bindir = base / "bin"
        bindir.mkdir()
        shutil.copy2(menu_pick_src, bindir / "menu-pick")
        (bindir / "menu-pick").chmod(0o755)
        pdf = base / "sample.pdf"
        pdf.write_bytes(b"%PDF-1.4\n")
        gs_log = base / "gs.log"
        write_exec(
            bindir / "gs",
            f"""#!{sys.executable}
import json, sys
from pathlib import Path
Path({str(gs_log)!r}).write_text(json.dumps(sys.argv[1:]), encoding="utf-8")
""",
        )

        # Pick index 2 (printer)
        write_exec(bindir / "vicinae", "#!/bin/sh\necho 2\n")
        res = subprocess.run(
            ["zsh", str(compress_pdf_src), str(pdf)],
            stdin=subprocess.DEVNULL,
            text=True,
            capture_output=True,
            env=make_base_env(bindir),
            check=False,
        )
        assert res.returncode == 0, res.stdout + res.stderr
        args = json.loads(gs_log.read_text(encoding="utf-8"))
        assert "-dPDFSETTINGS=/printer" in args, args

        # Cancel (empty stderr) -> exit 1, gs not invoked
        gs_log.unlink()
        write_exec(bindir / "vicinae", "#!/bin/sh\nexit 1\n")
        res_cancel = subprocess.run(
            ["zsh", str(compress_pdf_src), str(pdf)],
            stdin=subprocess.DEVNULL,
            text=True,
            capture_output=True,
            env=make_base_env(bindir),
            check=False,
        )
        assert res_cancel.returncode == 1, res_cancel.stdout + res_cancel.stderr
        assert "Cancelled" in res_cancel.stdout, repr(res_cancel.stdout)
        assert not gs_log.exists(), "gs must not run when cancelled"

        # Backend error (non-empty stderr) -> fallback to ebook
        write_exec(
            bindir / "vicinae",
            "#!/bin/sh\necho 'Failed to invoke dmenu: down' >&2\nexit 1\n",
        )
        res_fb = subprocess.run(
            ["zsh", str(compress_pdf_src), str(pdf)],
            stdin=subprocess.DEVNULL,
            text=True,
            capture_output=True,
            env=make_base_env(bindir),
            check=False,
        )
        assert res_fb.returncode == 0, res_fb.stdout + res_fb.stderr
        args_fb = json.loads(gs_log.read_text(encoding="utf-8"))
        assert "-dPDFSETTINGS=/ebook" in args_fb, args_fb


def test_adb_wifi_picker() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        bindir = base / "bin"
        bindir.mkdir()
        shutil.copy2(menu_pick_src, bindir / "menu-pick")
        (bindir / "menu-pick").chmod(0o755)
        adb_log = base / "adb.log"
        vicinae_log = base / "vicinae.log"
        write_exec(
            bindir / "adb",
            f"""#!{sys.executable}
import json, sys
from pathlib import Path
with Path({str(adb_log)!r}).open("a", encoding="utf-8") as f:
    f.write(json.dumps(sys.argv[1:]) + "\\n")
if "ip" in sys.argv:
    print("    inet 192.0.2.42/24 brd 192.0.2.255 scope global wlan0")
elif sys.argv[1:2] == ["connect"]:
    print("connected to 192.0.2.42:5555")
""",
        )
        write_exec(
            bindir / "sleep",
            "#!/bin/sh\nexit 0\n",
        )

        # Two USB devices, pick index 1 -> second serial
        write_exec(
            bindir / "mobile-device-list",
            """#!/bin/sh
if [ "$*" = "--platforms android --types usb --format tsv" ]; then
  printf 'android\\tser1\\tPhone One\\nandroid\\tser2\\tPhone Two\\n'
fi
""",
        )
        write_exec(
            bindir / "vicinae",
            f"""#!/bin/sh
echo called >> {str(vicinae_log)!r}
echo 1
""",
        )
        res = subprocess.run(
            ["zsh", str(adb_wifi_src)],
            stdin=subprocess.DEVNULL,
            text=True,
            capture_output=True,
            env=make_base_env(bindir),
            check=False,
        )
        assert res.returncode == 0, res.stdout + res.stderr
        calls = [json.loads(line) for line in adb_log.read_text(encoding="utf-8").splitlines()]
        assert any(c[:2] == ["-s", "ser2"] for c in calls), calls
        assert not any(c[:2] == ["-s", "ser1"] for c in calls), calls
        assert vicinae_log.exists()

        # Two USB devices, cancel -> exit 1, adb not invoked
        adb_log.unlink()
        write_exec(bindir / "vicinae", "#!/bin/sh\nexit 1\n")
        res_cancel = subprocess.run(
            ["zsh", str(adb_wifi_src)],
            stdin=subprocess.DEVNULL,
            text=True,
            capture_output=True,
            env=make_base_env(bindir),
            check=False,
        )
        assert res_cancel.returncode == 1, res_cancel.stdout + res_cancel.stderr
        assert "Cancelled" in res_cancel.stdout, repr(res_cancel.stdout)
        assert not adb_log.exists(), "adb must not run when cancelled"

        # Single USB device -> skip vicinae completely
        vicinae_log.unlink()
        write_exec(
            bindir / "mobile-device-list",
            """#!/bin/sh
if [ "$*" = "--platforms android --types usb --format tsv" ]; then
  printf 'android\\tonly1\\tOnly Phone\\n'
fi
""",
        )
        write_exec(
            bindir / "vicinae",
            f"""#!/bin/sh
echo called >> {str(vicinae_log)!r}
exit 1
""",
        )
        res_single = subprocess.run(
            ["zsh", str(adb_wifi_src)],
            stdin=subprocess.DEVNULL,
            text=True,
            capture_output=True,
            env=make_base_env(bindir),
            check=False,
        )
        assert res_single.returncode == 0, res_single.stdout + res_single.stderr
        assert not vicinae_log.exists(), "vicinae must be skipped for a single device"
        calls_single = [json.loads(line) for line in adb_log.read_text(encoding="utf-8").splitlines()]
        assert any(c[:2] == ["-s", "only1"] for c in calls_single), calls_single


test_menu_pick_gui_select()
test_menu_pick_gui_cancel()
test_menu_pick_gui_error()
test_menu_pick_gui_missing()
test_menu_pick_tty()
test_compress_pdf_picker()
test_adb_wifi_picker()
print("ok menu-pick and real-time script pickers")
