#!/usr/bin/env bash
set -euo pipefail

mkdir -p "$HOME/.local/bin"
if [[ -n ${GITHUB_PATH:-} ]]; then
	echo "$HOME/.local/bin" >>"$GITHUB_PATH"
fi

missing_apt=()
for cmd in zsh shellcheck jq; do
	command -v "$cmd" >/dev/null 2>&1 || missing_apt+=("$cmd")
done

pids=()
if ((${#missing_apt[@]} > 0)); then
	(
		sudo apt-get update -qq \
			-o Acquire::Languages=none \
			-o APT::Update::Post-Invoke-Success=""
		sudo env DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=l \
			apt-get install -qq -y --no-install-recommends "${missing_apt[@]}"
	) &
	pids+=("$!")
fi

(
	export INSTALLER_NO_MODIFY_PATH=1 UV_NO_MODIFY_PATH=1
	curl -LsSf https://astral.sh/uv/0.12.11/install.sh | sh
) &
pids+=("$!")

(
	export INSTALLER_NO_MODIFY_PATH=1 RUFF_NO_MODIFY_PATH=1
	curl -LsSf https://astral.sh/ruff/install.sh | sh
) &
pids+=("$!")

./install.sh --install-only &
pids+=("$!")

status=0
for pid in "${pids[@]}"; do
	wait "$pid" || status=1
done
exit "$status"
