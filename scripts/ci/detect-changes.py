#!/usr/bin/env python3
"""Select CI apply matrix targets from .github/ci-apply-targets.toml."""

import json
import os
import re
import subprocess
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = ROOT / ".github/ci-apply-targets.toml"


def glob_to_regex(pattern: str) -> re.Pattern[str]:
    """Translate a gitignore-style path glob (supporting **, *, ?) to a regex."""
    i = 0
    n = len(pattern)
    out = ["^"]
    while i < n:
        if pattern[i : i + 3] == "**/":
            out.append("(?:.+/)?")
            i += 3
        elif pattern[i : i + 3] == "/**":
            if i + 3 == n:
                out.append("/.*")
                i += 3
            elif pattern[i + 3] == "/":
                out.append("(?:/.+/|/)")
                i += 4
            else:
                out.append("/.*")
                i += 3
        elif pattern[i : i + 2] == "**":
            out.append(".*")
            i += 2
        elif pattern[i] == "*":
            out.append("[^/]*")
            i += 1
        elif pattern[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(pattern[i]))
            i += 1
    out.append("$")
    return re.compile("".join(out))


def load_config(path: Path = DEFAULT_CONFIG) -> dict:
    with path.open("rb") as fh:
        return tomllib.load(fh)


def select_targets(files: list[str] | None, config: dict) -> list[str]:
    target_order = list(config["targets"].keys())
    if files is None:
        return target_order

    rules = config["rules"]
    all_res = [glob_to_regex(p) for p in rules["all"]]
    skip_res = [glob_to_regex(p) for p in rules["skip"]]
    target_res = {
        name: [glob_to_regex(p) for p in patterns]
        for name, patterns in rules["targets"].items()
    }
    default_home = rules["default_home"]

    selected: set[str] = set()
    for path in files:
        if any(rx.match(path) for rx in all_res):
            selected.update(target_order)
            continue
        if any(rx.match(path) for rx in skip_res):
            continue
        matched_specific = False
        for name, rxs in target_res.items():
            if any(rx.match(path) for rx in rxs):
                selected.add(name)
                matched_specific = True
        if not matched_specific and path.startswith("home/"):
            selected.update(default_home)

    return [name for name in target_order if name in selected]


def changed_files_from_env() -> list[str] | None:
    if os.environ.get("EVENT_NAME") != "push":
        return None
    before = os.environ.get("BEFORE", "")
    after = os.environ.get("AFTER", "")
    repo = os.environ.get("REPO", "")
    if not repo or not before or set(before) == {"0"} or not after:
        return None
    proc = subprocess.run(
        ["gh", "api", f"repos/{repo}/compare/{before}...{after}"],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        return None
    data = json.loads(proc.stdout)
    files = [entry["filename"] for entry in data.get("files", [])]
    if not files or len(files) >= 300:
        return None
    return files


def main() -> None:
    config = load_config()
    files = changed_files_from_env()
    selected = select_targets(files, config)
    matrix = {"include": [config["targets"][name] for name in selected]}

    print("changed files:", files)
    print("selected apply targets:", selected)

    output_path = os.environ.get("GITHUB_OUTPUT")
    if output_path:
        with open(output_path, "a", encoding="utf-8") as fh:
            fh.write(f"matrix={json.dumps(matrix)}\n")
            fh.write(f"has_matrix={'true' if selected else 'false'}\n")


if __name__ == "__main__":
    main()
