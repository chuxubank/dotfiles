#!/usr/bin/env python3
"""Exercise Luvus selection without connecting to a real server."""

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

root = Path(sys.argv[1]).resolve()
with tempfile.TemporaryDirectory() as tmp:
    home = Path(tmp) / "test home"
    bindir = home / "bin"
    bindir.mkdir(parents=True)
    launcher = bindir / "luvus"
    shutil.copyfile(root / "home/bin/executable_luvus", launcher)
    launcher.chmod(0o755)
    fork, upstream = bindir / "luvus-fork", bindir / "luvus-upstream"
    for client in (fork, upstream):
        client.write_text(f"#!{sys.executable}\n" + '''
import json, os, sys
session = {k: v for k, v in os.environ.items() if k.startswith("LUVUS_")}
print(json.dumps([sys.argv, session]))
sys.exit(17)
''')
        client.chmod(0o755)

    def run(*args, code=0, directory=home, **session):
        result = subprocess.run(
            [launcher, *args], text=True, capture_output=True,
            env={"HOME": str(directory), "PATH": "/usr/bin:/bin", **session},
        )
        assert result.returncode == code, result
        return result.stdout.strip()

    def dispatch(client, *args, **session):
        assert json.loads(run(*args, code=17, **session)) == [[str(client), *args], session]

    assert run("use") == "fork"
    dispatch(fork)
    dispatch(fork, "--", "use", "upstream", "")
    upstream.chmod(0o644)
    run("use", "upstream", code=1)
    dispatch(fork)
    upstream.chmod(0o755)
    assert run("use", "upstream") == "upstream"
    assert run("use", directory=Path(tmp)) == "fork"
    for invalid in (("other",), ("",), ("fork", "extra")):
        run("use", *invalid, code=2)
        assert run("use") == "upstream"

    session = {"LUVUS_HOME": "/shared root", "LUVUS_SESSION": "work",
               "LUVUS_SOCKET_PATH": "/shared root/work.sock", "LUVUS_PANE_ID": "7"}
    dispatch(upstream, "workspace", "open", "a b", **session)
    dispatch(upstream)
    fork.unlink()
    run("use", "fork", code=1)
    dispatch(upstream)
    shutil.copy(upstream, fork)
    assert run("use", "fork") == "fork"
    dispatch(fork, "workspace", "list", **session)

print("ok Luvus launcher selection, shared session and argument forwarding")
