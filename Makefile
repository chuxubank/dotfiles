.PHONY: apply re-add diff status update edit install init plan verify

# Let chezmoi authenticate GitHub API requests using the token managed by gh.
# Only resolve it for targets that fetch externals, so verify/diff/status do
# not touch the Keychain.
ifneq ($(filter apply update,$(MAKECMDGOALS)),)
ifndef CHEZMOI_GITHUB_ACCESS_TOKEN
CHEZMOI_GITHUB_ACCESS_TOKEN := $(shell \
	if command -v gh >/dev/null 2>&1; then \
		gh auth token --hostname github.com 2>/dev/null; \
	fi)
export CHEZMOI_GITHUB_ACCESS_TOKEN
endif
endif

# Surface git-repo external refreshes in real time; see the shim itself
# (home/dot_local/libexec/chezmoi-git-shim/executable_git) for the rationale.
GIT_SHIM := $(HOME)/.local/libexec/chezmoi-git-shim

install:
	./install.sh --install-only

init:
	./install.sh --init

plan:
	chezmoi apply --dry-run --force --no-tty --verbose --exclude=encrypted,scripts,externals

apply:
	PATH="$(GIT_SHIM):$$PATH" chezmoi apply --init

re-add:
	chezmoi re-add

diff:
	chezmoi diff

status:
	chezmoi status

update:
	PATH="$(GIT_SHIM):$$PATH" chezmoi update

edit:
	chezmoi edit

verify:
	./scripts/verify.sh
