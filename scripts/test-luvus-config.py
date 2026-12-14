#!/usr/bin/env python3
"""Check the Luvus file merge and default-session reload with an offline CLI."""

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
    env = {"HOME": tmp, "PATH": tmp, "LUVUS_SESSION": "test", "LUVUS_SOCKET_PATH": "/other"}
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
assert sys.argv[1:] == ["--session", "default", "uhp", "proxy"]
assert "LUVUS_SESSION" not in os.environ and "LUVUS_SOCKET_PATH" not in os.environ
request = json.load(sys.stdin)
method = request["method"]
assert request["params"] == ({"name": "default"} if method == "session.status" else {})
base = Path.home()
with (base / "calls").open("a") as log:
    print(method, file=log)
print((base / method).read_text())
''')
    client.chmod(0o755)
    status = "session.status"
    get = "config.get"
    reload = "server.reload_config"

    def reply(method, **result):
        (sandbox / method).write_text(json.dumps({"id": "1", "result": result}))

    reply(status, session={"name": "default", "running": False})
    check(status)
    reply(status, session={"name": "test", "running": True})
    check(status, fail=True)
    reply(status, session={"name": "default", "running": True})
    reply(get, config=None)
    check(status, get, fail=True)
    config["layout"]["col_gap"] = 9
    reply(get, config=config)
    check(status, get)
    config["layout"]["workspace_paths"] = not config["layout"]["workspace_paths"]
    reply(get, config=config)
    reply(reload, type="unexpected")
    check(status, get, reload, fail=True)
    reply(reload, type="config_reloaded")
    check(status, get, reload)

print("ok Luvus config merge, default session, live preferences and reload retry")
