#!/usr/bin/env python3
"""Exercise Vicinae declarative store extension sync with an offline HTTP server."""

import http.server
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import zipfile
from pathlib import Path

from _testlib import render

root = Path(sys.argv[1]).resolve()
tmpl_path = root / "home/.chezmoiscripts/run_onchange_after_225_sync-vicinae-extensions.py.tmpl"
template = tmpl_path.read_text(encoding="utf-8")


def render_for(os_name, *, host_env="personal", device_type="laptop", extra=""):
    prefix = (
        f'{{{{- $_ := set .chezmoi "os" "{os_name}" -}}}}'
        f'{{{{- $_ := set . "host_env" "{host_env}" -}}}}'
        f'{{{{- $_ := set . "device_type" "{device_type}" -}}}}'
        + extra
    )
    return render(root, template, prefix=prefix)


# Gating checks
darwin_script = render_for("darwin")
assert darwin_script.startswith("#!/usr/bin/env python3\n"), darwin_script
assert "tinkerbells" in darwin_script and "it-tools" in darwin_script
assert render_for("linux").startswith("#!/usr/bin/env python3\n")
assert render_for("windows").strip() == ""
assert render_for("darwin", host_env="ci").strip() == ""
assert render_for("darwin", device_type="server").strip() == ""


def make_zip(entries: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, content in entries.items():
            zf.writestr(name, content)
    return buf.getvalue()


class MockStoreState:
    def __init__(self):
        self.calls: list[tuple[str, str]] = []
        self.vicinae_meta: dict[str, dict] = {}
        self.vicinae_zips: dict[str, bytes] = {}
        self.raycast_meta: dict[str, dict] = {}
        self.raycast_zips: dict[str, bytes] = {}
        self.fail_paths: set[str] = set()


def start_mock_server(state: MockStoreState):
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def do_GET(self):
            ua = self.headers.get("User-Agent", "")
            state.calls.append((self.path, ua))
            if self.path in state.fail_paths:
                self.send_response(404)
                self.end_headers()
                return
            if self.path in state.vicinae_meta:
                body = json.dumps(state.vicinae_meta[self.path]).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)
                return
            if self.path in state.vicinae_zips:
                body = state.vicinae_zips[self.path]
                self.send_response(200)
                self.send_header("Content-Type", "application/zip")
                self.end_headers()
                self.wfile.write(body)
                return
            if self.path in state.raycast_meta:
                body = json.dumps(state.raycast_meta[self.path]).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)
                return
            if self.path in state.raycast_zips:
                body = state.raycast_zips[self.path]
                self.send_response(200)
                self.send_header("Content-Type", "application/zip")
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(404)
            self.end_headers()

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server


def script_with_extensions(exts, *, os_name="darwin"):
    payload = json.dumps(json.dumps({"settings": {}, "extensions": exts}))
    return render_for(
        os_name,
        extra=f'{{{{- $_ := set . "vicinae" ({payload} | fromJson) -}}}}',
    )


# `when` gating inside extensions list
gated_exts = [
    {"store": "vicinae", "author": "tinkerbells", "name": "pass"},
    {
        "store": "raycast",
        "author": "capipo",
        "name": "mac-only",
        "when": {"enabled": {"os": "darwin"}},
    },
]
assert "mac-only" in script_with_extensions(gated_exts, os_name="darwin")
assert "mac-only" not in script_with_extensions(gated_exts, os_name="linux")

state = MockStoreState()
server = start_mock_server(state)
base = f"http://127.0.0.1:{server.server_port}"

try:
    with tempfile.TemporaryDirectory() as tmp:
        sandbox = Path(tmp)
        home = sandbox / "home"
        home.mkdir()
        xdg_data = sandbox / "xdg-data"
        xdg_state = sandbox / "xdg-state"
        bins = sandbox / "bin"
        bins.mkdir()
        fake_app = sandbox / "Vicinae.app"
        fake_app.mkdir()
        proc_log = sandbox / "proc.log"
        running_flag = sandbox / "vicinae.running"

        def write_stub(name: str, body: str) -> None:
            path = bins / name
            path.write_text("#!/bin/sh\n" + body, encoding="utf-8")
            path.chmod(0o755)

        write_stub(
            "pgrep",
            'printf "pgrep %s\\n" "$*" >> "$MOCK_PROC_LOG"\n'
            'case "$*" in\n'
            '  "-qx Vicinae") [ -f "$MOCK_RUNNING_FLAG" ] && exit 0 || exit 1 ;;\n'
            '  "-qx WindowServer") exit "${MOCK_WINDOWSERVER:-0}" ;;\n'
            '  *) exit 99 ;;\n'
            "esac\n",
        )
        write_stub(
            "pkill",
            'printf "pkill %s\\n" "$*" >> "$MOCK_PROC_LOG"\n'
            'rm -f "$MOCK_RUNNING_FLAG"\n'
            "exit 0\n",
        )
        write_stub(
            "launchctl",
            'printf "launchctl %s\\n" "$*" >> "$MOCK_PROC_LOG"\n'
            'exit "${MOCK_GUI_DOMAIN:-0}"\n',
        )
        write_stub(
            "open",
            'printf "open %s\\n" "$*" >> "$MOCK_PROC_LOG"\n'
            'exit "${MOCK_OPEN_STATUS:-0}"\n',
        )
        write_stub(
            "systemctl",
            'printf "systemctl %s\\n" "$*" >> "$MOCK_PROC_LOG"\n'
            'if [ "$2" = "is-active" ]; then [ -f "$MOCK_RUNNING_FLAG" ] && exit 0 || exit 3; fi\n'
            'exit "${MOCK_SYSTEMCTL_STATUS:-0}"\n',
        )

        ext_dir = (
            home / ".local/share/vicinae/extensions"
            if sys.platform == "darwin"
            else xdg_data / "vicinae/extensions"
        )
        # Unmanaged user-installed extension must survive every sync & prune.
        unmanaged = ext_dir / "local-user-ext"
        unmanaged.mkdir(parents=True)
        (unmanaged / "package.json").write_text('{"name":"local-user-ext"}', encoding="utf-8")

        def run_sync(exts, *, extra_env=None, expected=0, running=False):
            script_file = sandbox / "sync.py"
            script_file.write_text(script_with_extensions(exts), encoding="utf-8")
            proc_log.write_text("", encoding="utf-8")
            if running:
                running_flag.write_text("1", encoding="utf-8")
            elif running_flag.exists():
                running_flag.unlink()
            env = {
                "HOME": str(home),
                "PATH": f"{bins}{os.pathsep}/usr/bin{os.pathsep}/bin",
                "XDG_DATA_HOME": str(xdg_data),
                "XDG_STATE_HOME": str(xdg_state),
                "VICINAE_API_BASE": f"{base}/v1",
                "RAYCAST_API_BASE": f"{base}/raycast/v1",
                "VICINAE_APP": str(fake_app),
                "MOCK_PROC_LOG": str(proc_log),
                "MOCK_RUNNING_FLAG": str(running_flag),
            }
            if extra_env:
                env.update(extra_env)
            state.calls.clear()
            res = subprocess.run(
                [sys.executable, str(script_file)],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            assert res.returncode == expected, (res.returncode, res.stdout, res.stderr)
            return res, proc_log.read_text(encoding="utf-8").splitlines()

        # Configure mock releases for both Vicinae native and Raycast stores.
        state.vicinae_meta["/v1/store/tinkerbells/pass"] = {
            "checksum": "v1-pass",
            "downloadUrl": f"{base}/v1/store/tinkerbells/pass/download",
        }
        state.vicinae_zips["/v1/store/tinkerbells/pass/download"] = make_zip(
            {
                "pass/package.json": '{"name":"pass","version":"1"}',
                "pass/pass.js": "console.log('v1');",
            }
        )
        state.raycast_meta["/raycast/v1/extensions/demo/tool"] = {
            "updated_at": 1001,
            "download_url": f"{base}/raycast/dl/tool-1001.zip",
        }
        state.raycast_zips["/raycast/dl/tool-1001.zip"] = make_zip(
            {
                "tool/package.json": '{"name":"tool"}',
                "tool/index.js": "console.log('raycast-1001');",
            }
        )

        declared = [
            {"store": "vicinae", "author": "tinkerbells", "name": "pass"},
            {"store": "raycast", "author": "demo", "name": "tool"},
        ]

        # 1. CI env makes zero network requests.
        run_sync(declared, extra_env={"CI": "true"})
        assert state.calls == [], state.calls

        # 2. Fresh install of both stores while Vicinae is running triggers reload.
        _, proc_calls = run_sync(declared, running=True)
        assert (ext_dir / "store.vicinae.pass/pass.js").read_text() == "console.log('v1');"
        assert (ext_dir / "store.raycast.tool/index.js").read_text() == "console.log('raycast-1001');"
        assert all(ua.startswith("vicinae/") for _, ua in state.calls), state.calls
        assert (unmanaged / "package.json").is_file()
        if sys.platform == "darwin":
            assert "pkill -x Vicinae" in proc_calls and f"open -a {fake_app}" in proc_calls, proc_calls
        elif sys.platform.startswith("linux"):
            assert "systemctl --user restart vicinae.service" in proc_calls, proc_calls

        # 3. Second run with unchanged version skips zip downloads and skips restart.
        _, proc_calls = run_sync(declared, running=True)
        assert not any("download" in p or p.endswith(".zip") for p, _ in state.calls), state.calls
        assert proc_calls == [], proc_calls

        # 4. Upstream version bump replaces extension in place.
        state.vicinae_meta["/v1/store/tinkerbells/pass"]["checksum"] = "v2-pass"
        state.vicinae_zips["/v1/store/tinkerbells/pass/download"] = make_zip(
            {
                "pass/package.json": '{"name":"pass","version":"2"}',
                "pass/pass.js": "console.log('v2');",
            }
        )
        run_sync(declared)
        assert (ext_dir / "store.vicinae.pass/pass.js").read_text() == "console.log('v2');"
        assert not any(p.endswith(".zip") for p, _ in state.calls), "raycast zip must not re-download"

        # 5. Fail-closed on traversal zip or HTTP error: keeps previous files & skips pruning.
        state.vicinae_meta["/v1/store/tinkerbells/pass"]["checksum"] = "v3-evil"
        state.vicinae_zips["/v1/store/tinkerbells/pass/download"] = make_zip(
            {
                "pass/package.json": '{"name":"pass"}',
                "pass/../escape.txt": "boom",
            }
        )
        # Drop raycast tool from declared list at the same time to verify fail-closed prune skip.
        run_sync([declared[0]], expected=1)
        assert (ext_dir / "store.vicinae.pass/pass.js").read_text() == "console.log('v2');"
        assert (ext_dir / "store.raycast.tool/index.js").is_file(), "must not prune after error"
        assert not (ext_dir / "escape.txt").exists()
        assert not list(ext_dir.glob(".staging-*"))

        # 6. Missing package.json in archive is rejected cleanly.
        state.vicinae_meta["/v1/store/tinkerbells/pass"]["checksum"] = "v3-nopkg"
        state.vicinae_zips["/v1/store/tinkerbells/pass/download"] = make_zip(
            {"pass/pass.js": "no manifest"}
        )
        run_sync([declared[0]], expected=1)
        assert (ext_dir / "store.vicinae.pass/pass.js").read_text() == "console.log('v2');"

        # 7. Clean run after fixing upstream prunes removed managed extension, reloads running Vicinae, keeps unmanaged.
        state.vicinae_meta["/v1/store/tinkerbells/pass"]["checksum"] = "v2-pass"
        _, proc_calls = run_sync([declared[0]], running=True)
        assert (ext_dir / "store.vicinae.pass/pass.js").read_text() == "console.log('v2');"
        assert not (ext_dir / "store.raycast.tool").exists()
        assert (unmanaged / "package.json").is_file()
        if sys.platform == "darwin":
            assert "pkill -x Vicinae" in proc_calls and f"open -a {fake_app}" in proc_calls, proc_calls
        elif sys.platform.startswith("linux"):
            assert "systemctl --user restart vicinae.service" in proc_calls, proc_calls
finally:
    server.shutdown()
    server.server_close()

print("ok Vicinae store extensions: vicinae/raycast sync, idempotence, zip safety, and fail-closed prune")
