#!/bin/sh
set -eu

ROOT=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
CHEZMOI_SOURCE=${CHEZMOI_SOURCE:-$ROOT}
if ! SOURCE=$(CDPATH='' cd -- "$CHEZMOI_SOURCE" && pwd -P); then
	echo "verify: CHEZMOI_SOURCE is not a readable directory: $CHEZMOI_SOURCE" >&2
	exit 1
fi
CHEZMOI_SOURCE=$SOURCE
failed=0

tmpdir=$(mktemp -d)
trap 'rm -rf "$tmpdir"' EXIT
state="$tmpdir/chezmoistate.boltdb"
cache="$tmpdir/cache"
mkdir -p "$cache"
for candidate in \
	"${XDG_CONFIG_HOME:-$HOME/.config}/chezmoi/chezmoistate.boltdb" \
	"$HOME/Library/Application Support/chezmoi/chezmoistate.boltdb" \
	"${LOCALAPPDATA:-}/chezmoi/chezmoistate.boltdb"; do
	if [ -n "$candidate" ] && [ -f "$candidate" ]; then
		cp "$candidate" "$state"
		break
	fi
done

cm() {
	chezmoi --persistent-state "$state" --cache "$cache" "$@"
}

cd "$SOURCE"

for required in bash chezmoi jq python3 shellcheck ruff zsh; do
	if ! command -v "$required" >/dev/null 2>&1; then
		echo "verify: $required is not on PATH" >&2
		exit 1
	fi
done

CHECK_JSONSCHEMA_VERSION=0.38.0

run_template() {
	name=$1
	out=
	if ! out=$(cm execute-template --source "$CHEZMOI_SOURCE" "{{ includeTemplate \"$name\" . }}"); then
		echo "verify: $name failed" >&2
		failed=1
		return 1
	fi
	stripped=$(printf '%s' "$out" | tr -d '[:space:]')
	if [ "$stripped" != ok ]; then
		echo "verify: $name produced unexpected output:" >&2
		printf '%s\n' "$out" >&2
		failed=1
		return 1
	fi
	echo "ok $name"
}

# Validate static declaration contracts before templates consume typed fields.
# One interpreter load when uvx is available; without uvx, the pinned
# check-jsonschema binary runs the same manifest. Exit 1 aborts on data/schema
# failures; exit 2 is only the workflow file, which must not hide later checks.
schema_script="$tmpdir/check-schemas.py"
python3 -c 'import pathlib, sys; pathlib.Path(sys.argv[1]).write_text(sys.stdin.read(), encoding="utf-8")' "$schema_script" <<'PY'
import subprocess
import sys
from pathlib import Path

source = Path(sys.argv[1])
mode = sys.argv[2]


def run(args):
    if mode == "inprocess":
        from check_jsonschema.cli import main

        code = main.main(list(args), standalone_mode=False)
        return int(code or 0)
    return subprocess.run(["check-jsonschema", *args], check=False).returncode


def instances(schema, paths):
    files = [str(path) for path in paths]
    if not files:
        print(f"verify: no files for {schema.name}", file=sys.stderr)
        return 1
    return run(
        ["--schemafile", str(schema), "--regex-variant", "python", *files]
    )


schemas = sorted((source / "schemas").glob("*.schema.json"))
if not schemas or run(["--check-metaschema", *[str(path) for path in schemas]]):
    sys.exit(1)

data = source / "home/.chezmoidata"
packages = data / "packages"
groups = (
    ("tools.schema.json", [data / "tools.yaml"]),
    ("defaults.schema.json", [data / "defaults.yaml"]),
    ("directories.schema.json", [data / "directories.yaml"]),
    ("environment.schema.json", [data / "environment.yaml"]),
    ("integrations.schema.json", [data / "integrations.yaml"]),
    ("keyboards.schema.json", [data / "keyboards.yaml"]),
    ("luvus.schema.json", [data / "luvus.yaml"]),
    ("path.schema.json", [data / "path.toml"]),
    ("plugin-managers.schema.json", [data / "plugin-managers.yaml"]),
    ("policies.schema.json", [data / "policies.yaml"]),
    ("mcp.schema.json", [data / "mcp.yaml"]),
    ("repositories.schema.json", [data / "repositories.yaml"]),
    ("services.schema.json", [data / "services.yaml"]),
    ("tailscale.schema.json", [data / "tailscale.yaml"]),
    ("vicinae.schema.json", [data / "vicinae.yaml"]),
    ("workspaces.schema.json", [data / "workspaces.yaml"]),
    ("ci-apply-targets.schema.json", [source / ".github/ci-apply-targets.toml"]),
    (
        "packages.schema.json",
        sorted(packages.glob("*.toml")) + sorted((packages / "brew").glob("*.toml")),
    ),
    ("skills.schema.json", sorted((data / "skills").glob("*.yaml"))),
    ("plugins.schema.json", sorted((data / "plugins").glob("*.yaml"))),
    (
        "llm-policy.schema.json",
        sorted((data / "llm").glob("*.yaml"))
        + sorted((data / "llm" / "tools").glob("*.yaml"))
        + sorted((data / "llm" / "catalogs").glob("*.yaml")),
    ),
)
validated_data = {path.resolve() for _, paths in groups for path in paths}
discovered_data = {
    path.resolve()
    for path in data.rglob("*")
    if path.is_file() and path.suffix in {".yaml", ".yml", ".toml"}
}
unvalidated = sorted(
    path.relative_to(source).as_posix() for path in discovered_data - validated_data
)
if unvalidated:
    print(f"verify: unvalidated data file(s): {', '.join(unvalidated)}", file=sys.stderr)
    sys.exit(1)
for name, paths in groups:
    if instances(source / "schemas" / name, paths):
        sys.exit(1)
if run(
    [
        "--builtin-schema",
        "vendor.github-workflows",
        str(source / ".github/workflows/ci.yaml"),
    ]
):
    sys.exit(2)
sys.exit(0)
PY
schema_status=0
if command -v uvx >/dev/null 2>&1; then
	uvx --from "check-jsonschema==$CHECK_JSONSCHEMA_VERSION" python3 "$schema_script" "$SOURCE" inprocess || schema_status=$?
elif command -v check-jsonschema >/dev/null 2>&1 &&
	[ "$(check-jsonschema --version)" = "check-jsonschema, version $CHECK_JSONSCHEMA_VERSION" ]; then
	python3 "$schema_script" "$SOURCE" cli || schema_status=$?
else
	echo "verify: uvx or check-jsonschema $CHECK_JSONSCHEMA_VERSION is required" >&2
	exit 1
fi
if [ "$schema_status" -eq 2 ]; then
	failed=1
elif [ "$schema_status" -ne 0 ]; then
	exit 1
fi

run_template verify/contracts
run_template verify/model

# Independent of each other. The state db is single-writer, so each job gets
# a copy; the HTTP cache is safe to share.
: >"$tmpdir/py.jobs"
start_py() {
	_log=$tmpdir/py.$1.log
	_copy=$tmpdir/py.$1.boltdb
	shift
	if [ -f "$state" ]; then
		cp "$state" "$_copy"
	fi
	(
		CHEZMOI_VERIFY_STATE="$_copy" CHEZMOI_VERIFY_CACHE="$cache" "$@"
	) >"$_log" 2>&1 &
	printf '%s|%s\n' "$!" "$_log" >>"$tmpdir/py.jobs"
}
found_tests=0
for test in "$SOURCE"/scripts/tests/*.sh; do
	[ -f "$test" ] || continue
	base=${test##*/}
	case $base in
	_*) continue ;;
	esac
	found_tests=1
	start_py "sh-${base%.sh}" sh "$test" "$SOURCE"
done
for test in "$SOURCE"/scripts/tests/*.py; do
	[ -f "$test" ] || continue
	base=${test##*/}
	case $base in
	_*) continue ;;
	esac
	found_tests=1
	start_py "py-${base%.py}" python3 "$test" "$SOURCE"
done
if [ "$found_tests" -eq 0 ]; then
	echo "verify: no scripts/tests/* test files found" >&2
	failed=1
fi

run_credentials_check() {
	python3 - "$SOURCE" <<'PY'
import os
import re
import sys
from pathlib import Path

root = Path(sys.argv[1])
skip_dirs = {".git", ".ruff_cache", "__pycache__"}
skip_suffixes = {".asc", ".gpg", ".png", ".jpg", ".jpeg", ".webp", ".ico"}
secret_res = [
    re.compile(r"BEGIN (?:RSA |OPENSSH |EC |DSA )?PRIVATE KEY"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"ghp_[A-Za-z0-9]{20,}"),
    re.compile(r"""(?i)\bpassword\s*=\s*["'][^"'{$\n]{4,}["']"""),
    re.compile(r"""(?i)\bsecret\s*=\s*["'][^"'{$\n]{4,}["']"""),
    re.compile(r"""(?i)\btoken\s*=\s*["'][^"'{$\n]{4,}["']"""),
    # Quoted rclone-style pass, excluding destination paths.
    re.compile(r"""(?i)\bpass\s*=\s*["'][^"'{$\n./][^"'{$\n]{2,}["']"""),
]
failed = False
tools_text = (root / "home/.chezmoidata/tools.yaml").read_text(encoding="utf-8")
tools_match = re.search(
    r"^tools:[ \t]*\n(.*?)(?=^[A-Za-z_]|\Z)",
    tools_text,
    re.MULTILINE | re.DOTALL,
)
tools_block = tools_match.group(1) if tools_match else ""
owner_names = set(
    re.findall(
        r"^  ([a-z0-9][a-z0-9-]*):(?:[ \t]*\{\})?[ \t]*(?:#.*)?$",
        tools_block,
        re.MULTILINE,
    )
)
for path in (root / "home/.chezmoiscripts").glob("*.py.tmpl"):
    name = path.name
    for owner in owner_names:
        if re.search(rf"(?:setup|teardown)-{re.escape(owner)}\.py\.tmpl$", name):
            print(
                f"verify: integration owner {owner} has a dedicated lifecycle script: {name}",
                file=sys.stderr,
            )
            failed = True
for owner in owner_names:
    adapter = root / "home/.chezmoitemplates" / owner
    for filename in ("run.py", "cleanup.py"):
        path = adapter / filename
        if path.exists():
            print(
                f"verify: integration owner {owner} has a dedicated adapter: {path.relative_to(root)}",
                file=sys.stderr,
            )
            failed = True
for dirpath, dirnames, filenames in os.walk(root):
    dirnames[:] = sorted(d for d in dirnames if d not in skip_dirs)
    for filename in sorted(filenames):
        path = Path(dirpath) / filename
        if not path.is_file():
            continue
        rel = path.relative_to(root).as_posix()
        if path.suffix.lower() in skip_suffixes:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for i, line in enumerate(text.splitlines(), 1):
            if 'includeTemplate "safe/pass"' in line or "includeTemplate 'safe/pass'" in line:
                continue
            for rx in secret_res:
                if rx.search(line):
                    print(f"verify: possible secret {rel}:{i}: {line.strip()}", file=sys.stderr)
                    failed = True
if failed:
    sys.exit(1)
print("ok credentials")
PY
}

export PYTHONPYCACHEPREFIX="$tmpdir"
: >"$tmpdir/syntax_failed"

mark_syntax_failed() {
	echo 1 >"$tmpdir/syntax_failed"
}

check_shell_batch() {
	interp=$1
	list=$tmpdir/shell.$interp
	[ -s "$list" ] || return 0
	set --
	while IFS='	' read -r src file; do
		if ! "$interp" -n "$file"; then
			echo "verify: $interp -n failed: $src" >&2
			mark_syntax_failed
		fi
		set -- "$@" "$file"
	done <"$list"
	case $interp in
	sh | bash)
		if ! shellcheck --severity=warning --shell="$interp" "$@"; then
			echo "verify: shellcheck ($interp) failed" >&2
			mark_syntax_failed
		fi
		;;
	esac
}

check_python_batch() {
	list=$tmpdir/python.list
	[ -s "$list" ] || return 0
	if ! python3 -W error::SyntaxWarning -W error::DeprecationWarning - "$list" <<'PY'; then
import py_compile
import sys
from pathlib import Path

failed = False
for line in Path(sys.argv[1]).read_text(encoding="utf-8").splitlines():
    src, file_path = line.split("\t", 1)
    try:
        py_compile.compile(file_path, dfile=src, doraise=True)
    except (py_compile.PyCompileError, Warning, OSError) as exc:
        msg = getattr(exc, "msg", str(exc))
        print(msg, file=sys.stderr)
        print(f"verify: python3 py_compile failed: {src}", file=sys.stderr)
        failed = True
if failed:
    sys.exit(1)
PY
		mark_syntax_failed
	fi
	set --
	while IFS='	' read -r _src file; do
		set -- "$@" "$file"
	done <"$list"
	if ! ruff check --quiet --no-cache --select E9,F63,F7,F82 "$@"; then
		echo "verify: ruff failed" >&2
		mark_syntax_failed
	fi
}

run_script_checks() {
	render_dir="$tmpdir/rendered-templates"
	mkdir -p "$render_dir"
	if ! python3 - "$SOURCE" "$state" "$cache" "$render_dir" <<'PY'; then
import concurrent.futures
import os
import shutil
import subprocess
import sys
from pathlib import Path

source, state, cache, render_dir = map(Path, sys.argv[1:])
home = source / "home"
# Fresh-machine modify templates see an empty destination, not a missing key.
empty_stdin = b'{{- $_ := set .chezmoi "stdin" "" -}}\n'


def kind_of(template: Path):
    relative = template.relative_to(home).as_posix()
    if relative == ".chezmoi.toml.tmpl" or relative.startswith(".chezmoitemplates/"):
        return None
    name = template.name
    # modify_* is the destination-merge contract, even without a .tmpl suffix.
    if name.startswith("modify_"):
        return "modify"
    if not name.endswith(".tmpl"):
        return None
    if name.startswith(("executable_", "run_")) or b"#!" in template.read_bytes():
        return "script"
    return "template"


items = []
for path in sorted(home.rglob("*")):
    if not path.is_file():
        continue
    kind = kind_of(path)
    if kind:
        items.append((kind, path))

# Also cross-render OS-gated scripts for the other target OSes so template
# errors and shell bugs in darwin/linux/windows/android scripts fail everywhere.
import subprocess as _sp

host_os = _sp.check_output(
    ["chezmoi", "execute-template", "{{ .chezmoi.os }}"],
    text=True,
).strip()
cross_os_targets = tuple(o for o in ("darwin", "linux", "windows", "android") if o != host_os)
cross_items = []
for kind, path in items:
    if kind != "script":
        continue
    rel = path.relative_to(home).as_posix()
    if not rel.startswith(".chezmoiscripts/"):
        continue
    for target_os in cross_os_targets:
        cross_items.append((target_os, path))


def render_chunk(index_chunk):
    index, chunk = index_chunk
    # bolt is single-writer. Renders inside one worker are sequential, so they
    # share a copy instead of cloning the state db for every template.
    worker_state = render_dir / f"worker-{index}.boltdb"
    if state.exists():
        shutil.copy2(state, worker_state)
    env = os.environ.copy()
    # safe/pass must not touch the live store while verification renders.
    env["CI"] = "true"
    rendered = []
    for entry in chunk:
        if len(entry) == 3:
            target_os, kind, template = entry
            rel = template.relative_to(source).as_posix()
            out_rel = f"__os_{target_os}/{rel}"
            worker = render_dir / out_rel
            cmd_args = [
                "execute-template",
                "--source",
                str(source),
                "--override-data",
                f'{{"chezmoi":{{"os":"{target_os}"}},"os_version":""}}',
            ]
            manifest_kind = "cross-script"
            manifest_name = f"{rel} [os={target_os}]"
        else:
            kind, template = entry
            rel = template.relative_to(source).as_posix()
            out_rel = rel
            worker = render_dir / out_rel
            cmd_args = ["execute-template", "--source", str(source)]
            manifest_kind = kind
            manifest_name = rel
        worker.parent.mkdir(parents=True, exist_ok=True)
        data = template.read_bytes()
        if kind == "modify":
            data = empty_stdin + data
        result = subprocess.run(
            [
                "chezmoi",
                "--persistent-state",
                str(worker_state),
                "--cache",
                str(cache),
                *cmd_args,
            ],
            input=data,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
            check=False,
        )
        worker.write_bytes(result.stdout)
        worker.with_suffix(worker.suffix + ".stderr").write_bytes(result.stderr)
        rendered.append((manifest_kind, manifest_name, out_rel, result.returncode))
    return rendered


all_items = list(items) + [(os_name, "script", p) for os_name, p in cross_items]
workers = min(8, len(all_items) or 1)
chunks = [all_items[i::workers] for i in range(workers)]
with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as executor:
    groups = executor.map(render_chunk, enumerate(c for c in chunks if c))
results = [item for group in groups for item in group]
results.sort(key=lambda item: (item[0], item[1]))

with (render_dir / "manifest").open("w", encoding="utf-8") as manifest:
    for manifest_kind, manifest_name, out_rel, status in results:
        print(manifest_kind, manifest_name, out_rel, status, sep="\t", file=manifest)
PY
	echo "verify: could not render templates" >&2
	mark_syntax_failed
fi

if ! python3 - "$SOURCE" "$render_dir" "$tmpdir" <<'PY'; then
import os
import re
import sys
from pathlib import Path

source, render_dir, tmpdir = map(Path, sys.argv[1:])
heredoc_dir = tmpdir / "heredocs"
heredoc_re = re.compile(
    r"(?<![\w.-])python3?(?![\w.-])[^\n<]*<<-?[ \t]*"
    r"(?:'([^']+)'|\"([^\"]+)\"|\\([^ \t\r\n]+))"
)
skip_dirs = {".git", "__pycache__", ".ruff_cache", ".chezmoitemplates"}
shells = {"sh": [], "bash": [], "zsh": []}
pythons = []
failed = False


def first_nonblank_line(path: Path):
    try:
        with path.open("rb") as fh:
            for raw in fh:
                if raw.strip():
                    return raw.decode("utf-8", errors="ignore").rstrip("\r\n")
    except OSError:
        return None
    return None


def extract_python_heredocs(src: str, path: Path):
    global failed
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    block = 0
    for line_number, line in enumerate(lines):
        if line.lstrip().startswith("#"):
            continue
        match = heredoc_re.search(line)
        if not match:
            continue
        delimiter = next(value for value in match.groups() if value is not None)
        strip_tabs = "<<-" in line[match.start() : match.end()]
        body = []
        for body_line in lines[line_number + 1 :]:
            candidate = body_line.rstrip("\r\n")
            if (candidate.lstrip("\t") if strip_tabs else candidate) == delimiter:
                break
            body.append(body_line)
        else:
            print(
                f"verify: unclosed quoted Python heredoc in {path}:{line_number + 1}",
                file=sys.stderr,
            )
            print(f"verify: Python heredoc extraction failed: {src}", file=sys.stderr)
            failed = True
            return
        block += 1
        out_path = heredoc_dir / f"{src}.heredoc-{block}.py"
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text("".join(body), encoding="utf-8")
        pythons.append((f"{src} Python heredoc {block}", str(out_path)))


def classify_shebang(src: str, path: Path, first: str):
    if not first.startswith("#!"):
        return
    if "zsh" in first:
        interp = "zsh"
    elif "bash" in first:
        interp = "bash"
    elif first.startswith(("#!/bin/sh", "#!/usr/bin/env sh")):
        interp = "sh"
    elif "python" in first:
        pythons.append((src, str(path)))
        return
    else:
        return
    shells[interp].append((src, str(path)))
    extract_python_heredocs(src, path)


manifest = render_dir / "manifest"
if manifest.is_file():
    for line in manifest.read_text(encoding="utf-8").splitlines():
        kind, tmpl, out_rel, status_str = line.split("\t")
        out = render_dir / out_rel
        if int(status_str) != 0:
            print(f"verify: template failed: {tmpl}", file=sys.stderr)
            err_file = out.with_suffix(out.suffix + ".stderr")
            if err_file.is_file():
                sys.stderr.write(err_file.read_text(encoding="utf-8", errors="replace"))
            failed = True
            continue
        # Syntax checks stay on script templates. modify_* and other configs are
        # only required to render, including an empty fresh-machine stdin.
        if kind not in ("script", "cross-script"):
            continue
        first = first_nonblank_line(out)
        if first is None:
            continue
        if out_rel.endswith(".ps1.tmpl"):
            continue
        if not first.startswith("#!"):
            print(f"verify: executable template has no shebang: {tmpl}", file=sys.stderr)
            failed = True
            continue
        classify_shebang(tmpl, out, first)

for dirpath, dirnames, filenames in os.walk(source):
    dirnames[:] = sorted(d for d in dirnames if d not in skip_dirs)
    for filename in sorted(filenames):
        if filename.endswith((".tmpl", ".pyc")):
            continue
        path = Path(dirpath) / filename
        if not path.is_file():
            continue
        rel = path.relative_to(source).as_posix()
        if rel.endswith(".py"):
            pythons.append((rel, str(path)))
            continue
        first = first_nonblank_line(path)
        if first and first.startswith("#!"):
            classify_shebang(rel, path, first)

for interp, entries in shells.items():
    with (tmpdir / f"shell.{interp}").open("w", encoding="utf-8") as fh:
        for src, file_path in entries:
            print(src, file_path, sep="\t", file=fh)

with (tmpdir / "python.list").open("w", encoding="utf-8") as fh:
    for src, file_path in pythons:
        print(src, file_path, sep="\t", file=fh)

if failed:
    sys.exit(1)
PY
	mark_syntax_failed
fi

	check_shell_batch sh
	check_shell_batch bash
	check_shell_batch zsh
	check_python_batch

	if [ -s "$tmpdir/syntax_failed" ]; then
		return 1
	fi
	echo "ok scripts"
}

run_credentials_check >"$tmpdir/credentials.log" 2>&1 &
credentials_pid=$!
run_script_checks >"$tmpdir/scripts.log" 2>&1 &
scripts_pid=$!

while IFS='|' read -r pid log; do
	if ! wait "$pid"; then
		failed=1
	fi
	cat "$log"
done <"$tmpdir/py.jobs"

if ! wait "$credentials_pid"; then
	failed=1
fi
cat "$tmpdir/credentials.log"

if ! wait "$scripts_pid"; then
	failed=1
fi
cat "$tmpdir/scripts.log"

if [ "$failed" -ne 0 ]; then
	echo "verify: failed" >&2
	exit 1
fi
echo "verify: ok"
