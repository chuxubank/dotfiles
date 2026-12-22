#!/usr/bin/env python3
"""Check the Luvus file merge and per-session reload with an offline CLI."""

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from _testlib import render

root = Path(sys.argv[1]).resolve()
home = root / "home"
after = (home / ".chezmoiscripts/run_after_959_reload-luvus-config.sh.tmpl").read_text()
modify = (home / "private_dot_luvus/modify_config.json").read_text()
enabled = '{{- $_ := set .tools "luvus" (dict) -}}'
disabled = '{{- $_ := set .tools "luvus" (dict "when" (dict "enabled" false)) -}}'
assert not render(root, after, prefix=disabled).strip()
script = render(root, after, prefix=enabled)
assert script.startswith("#!/bin/sh")

existing = {"layout": {"col_gap": 7}, "language": "es"}
stdin = '{{- $_ := set .chezmoi "stdin" ' + json.dumps(json.dumps(existing)) + ' -}}'
config = json.loads(render(root, modify, prefix=stdin))
assert config["layout"]["col_gap"] == 7 and config["language"] == "es"

with tempfile.TemporaryDirectory() as tmp:
    sandbox = Path(tmp)
    env = {
        "HOME": tmp,
        "PATH": tmp,
        "LUVUS_SESSION": "test",
        "LUVUS_HOME": "/other",
        "LUVUS_SOCKET_PATH": "/other/luvus.sock",
    }
    (sandbox / "jq").symlink_to(shutil.which("jq"))
    log = sandbox / "calls"

    def check(*expected, fail=False):
        log.write_text("")
        result = subprocess.run(["/bin/sh"], input=script, text=True, env=env, capture_output=True)
        assert (result.returncode != 0) == fail, result.stderr
        assert log.read_text().splitlines() == list(expected), result.stderr

    check()  # No installed client.
    client = sandbox / "luvus"
    client.write_text(f"#!{sys.executable}\n" + '''
import json, os, sys
from pathlib import Path
assert not any(key.startswith("LUVUS_") for key in os.environ)
base = Path.home()
if sys.argv[1:] == ["session", "list", "--json"]:
    call = "sessions"
else:
    assert sys.argv[1] == "--session" and sys.argv[3:] == ["uhp", "proxy"]
    request = json.load(sys.stdin)
    assert request["params"] == {}
    call = sys.argv[2] + "." + request["method"]
with (base / "calls").open("a") as log:
    print(call, file=log)
if not (base / call).exists():
    sys.exit(1)
print((base / call).read_text())
''')
    client.chmod(0o755)

    def sessions(**states):
        rows = [{"name": name, "running": running} for name, running in states.items()]
        (sandbox / "sessions").write_text(json.dumps({"sessions": rows}))

    def reply(call, **result):
        (sandbox / call).write_text(json.dumps({"id": "1", "result": result}))

    check("sessions", fail=True)  # Discovery failed.
    sessions()
    check("sessions")
    sessions(default=False, test=False)
    check("sessions")
    sessions(default="invalid")
    check("sessions", fail=True)

    config["layout"]["col_gap"] = 9
    reply("default.config.get", config=config)
    reply("test.config.get", config=config)
    sessions(default=False, test=True)
    check("sessions", "test.config.get")
    sessions(default=True, idle=False, test=True)
    check("sessions", "default.config.get", "test.config.get")

    config["layout"]["workspace_paths"] = not config["layout"]["workspace_paths"]
    reply("test.config.get", config=config)
    reply("test.server.reload_config", type="config_reloaded")
    check("sessions", "default.config.get", "test.config.get", "test.server.reload_config")
    reply("default.config.get", config=None)
    check("sessions", "default.config.get", "test.config.get", "test.server.reload_config", fail=True)

    reply("default.config.get", config=config)
    both = (
        "sessions", "default.config.get", "default.server.reload_config",
        "test.config.get", "test.server.reload_config",
    )
    check(*both, fail=True)  # The first proxy fails, the second still runs.
    reply("default.server.reload_config", type="unexpected")
    check(*both, fail=True)
    reply("default.server.reload_config", type="config_reloaded")
    check(*both)

print("ok Luvus config merge, running sessions, selective reload and partial failure")
