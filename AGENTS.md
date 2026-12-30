# Repository instructions

## Host environment safety

**Apply changes to the live host only when the user explicitly requests it.**
A request to verify changes never authorizes deployment. This covers
`chezmoi apply`, `chezmoi update`, `chezmoi init --apply`, `make apply`,
`make update`, bare `./install.sh`, `./install.sh --apply` and equivalents.
Do not bypass this rule with environment variables, a PTY, disabled hooks
or direct execution of managed scripts.

Validate with `make verify`, `make plan`, `chezmoi cat`, `chezmoi diff`,
`chezmoi execute-template` or `chezmoi apply --dry-run`. During validation,
leave host packages, externals and live trust settings untouched.

## Documentation and comments

Document workflows, constraints and non-obvious reasons once. Link to the
owning files for mutable values and use placeholders in examples. Remove
stale snapshots and repetition. Comment only on hidden constraints, ordering
or intent. Update docs when rules or workflows change.

Keep `README.org` a short map of behaviors and links. Apps or packages using
an existing install path need no separate heading.

## Keyboard documentation

Update `README.org` and the detailed references alongside shortcut changes.
Use the configuration as the source of truth. Show defaults and current
bindings in the references and highlight deliberate changes.

- Ghostty, WezTerm, Herdr, Zellij — update the terminal/mux summary and
  matching file in `docs/keybindings/`.
- Pi, OMP — update the in-pane summary, `docs/keybindings/agents/README.md`
  (shared Emacs set) and the corresponding `pi.md` or `omp.md` there.

Run `make verify` after keyboard configuration or documentation changes.

## Templates and scripts

Inline single-consumer logic in the target, including `modify_` templates.
Extract an `includeTemplate` only for reuse or a separately testable contract.

Each `run_onchange` script is a unit of success and retry in chezmoi. Split
independent work by ecosystem or transaction and keep dependent commands
together. Prefer script boundaries over custom checkpoints. Run stable
prerequisites first because a failure can block later scripts.

For normal noninteractive, idempotent tool initialization, declare `setup` in
`home/.chezmoidata/tools.yaml` instead of adding per-tool `run_onchange`
scripts when the shared executor can own it. See [Tool lifecycle](docs/tool-lifecycle.md).
Preserve separate scripts or earlier hooks when install or download timing,
privilege, package boundaries, or pre-tool prerequisites require it (for example
`directories.yaml` and `run_onchange_before_010_00_setup-directories.sh.tmpl`).

Render each affected script, check shell syntax and both success and failure
exit statuses without running real operations, then run `make verify`.

## Homebrew

- Declare third-party taps and scoped trust in
  `home/.chezmoidata/packages/brew/taps.toml` alongside the package, even
  for auto-taps. Use `trusted.formula` or `trusted.cask` for one item and
  `trusted.formulae` or `trusted.casks` for several. Keep new keys in sync
  with `schemas/packages.schema.json`. Justify any whole-tap trust.
- A tool-owned cask lists only its name and `owner`. Put host, disk and OS
  limits on the tool in `tools.yaml`. Unowned casks keep their own `when`.

Check the rendered Brewfile for the package and its tap trust. Verify owned
casks appear only with their tool enabled. Then run `make verify`.

## macOS app externals

For apps unavailable in Homebrew, use the non-CI darwin block in
`home/Applications/.chezmoiexternal.toml.tmpl`. Never install them via `run_`.

- Tar and zip archives unpack into `~/Applications`. For DMGs, mount in the
  entry's `filter` and emit `format = "tar"` with `COPYFILE_DISABLE=1 tar`.
  Preserve framework symlinks and avoid macOS pax headers.
- Set `exact` on notarized bundles so stale files cannot break the seal.
  Each apply restores the cached archive. Render self-updating apps only
  while absent. Leave other entries unconditional for managed replacement.
  Use a weekly `refreshPeriod` in both cases.
- Add apps to `home/.chezmoiscripts/darwin/run_onchange_after_200_remove-quarantine.sh.tmpl`
  only for confirmed Gatekeeper quarantine blocks. Unlike Homebrew casks,
  these externals arrive without quarantine. Recursive `xattr` can fail on
  read-only bundle contents.

Render the external and run `make verify`.

## External repositories

Keep paths in `home/.chezmoidata/path.toml` and all managed Git clone metadata
in `home/.chezmoidata/repositories.yaml`, ordered by path namespace and key.
Use `home/.chezmoiexternals/repositories.toml.tmpl` as the sole Git renderer.
Keep non-Git externals in their specialized files.

Scope private and host-specific repositories with `when.enabled` or
`when.disabled`. Verify unique rendered destinations across all externals.
Duplicates silently overwrite earlier entries. See [ADR 0004](docs/adr/0004-repository-metadata.md).

Never run a live `chezmoi apply --exclude=externals` when an `exact_` directory
contains external children (such as Anki's `exact_addons21` populated by
`home/.chezmoiexternals/anki.toml.tmpl`): omitting externals makes those
directories look undeclared and prunes them (`make plan` is safe only because
it passes `--dry-run`).

## LLM provider aliases

- Use `iv-codex` and `iv-cc` for their respective tokens. Build both catalogs
  from enumerated IV models and models.dev metadata. Custom aliases inherit
  no bundled cards. Reserve `openai` and `anthropic` for `/login`.
- The default token uses `iv` for OpenAI and `iv-anthropic` for Anthropic
  (`claude.fable` only). OpenCode and Craft write separate provider objects.
  Claude Code selects one endpoint (`iv-cc` or Magpie). Keep their auth
  separate from Pi's `auth.json`.
- Catalogs merge. Qualify ambiguous IDs and all role and default references.
  Pin OMP picker providers. Keep Pi picker families unprefixed to show every
  copy. `llm.models` defines family minimum releases independently of globs.
- Omit OpenRouter from Pi, OMP, Hermes and OpenCode. `models: false` still
  injects the key and enables bundled models. Keep it for tools that route
  through it, including Goose and gptel.

See [ADR 0005](docs/adr/0005-llm-provider-aliases.md) and [ADR 0010](docs/adr/0010-iv-codex-iv-cc.md).

## OMP model roles

`home/.chezmoidata/llm/tools/omp.yaml` owns both profiles. Global roles render
through `home/dot_omp/private_agent/modify_config.yml` and prefer IV before
subscriptions. The wrapper loads the personal profile for `paths.yaml`
matches and excludes IV even on IV hosts.

List role targets in `enabled_models`. Assign a role only to change the
fallback model or effort. Check each model's supported efforts separately.
Keep assignments in data and selection rules in [model roles](docs/llm/model-roles.md).
See [ADR 0006](docs/adr/0006-omp-model-role-tiers.md).

Explicitly verify the non-IV tier with this render.

```sh
chezmoi execute-template '{{- $c := includeTemplate "llm/tool-config" (mergeOverwrite (deepCopy .) (dict "tool" "omp" "host_env" "personal")) | fromJson -}}
{{ range $r, $m := $c.default_models }}{{ $r }}={{ $m }}
{{ end }}'
```

## OMP catalog overlays

For `models: false`, `model-config/omp` copies the full models.dev card onto
the exact ID. Keep subscription list prices for role comparisons. Copy only
`cost` across effort siblings to preserve live names and context windows.

Skip overlays for OMP Cursor. Its bundled catalog and discovery supply prices
and windows. Pi's Cursor SDK reports zero prices, so project rates from
`home/.chezmoidata/llm/catalogs/cursor.yaml` and Fast rates only from `fast`.
Emit the Pi alias, projected IDs and `llm.providers.cursor.enabled_models`
globs only when the plugin is enabled. See [ADR 0009](docs/adr/0009-omp-models-dev-overlays.md).

## Cursor Cloud

Run `CI=true make verify`. `safe/pass` skips secret lookup on `ci` and `cloud`
hosts or when `CI` or `GITHUB_ACTIONS` is set. For bootstrap use only
`./install.sh --install-only`. Non-interactive `chezmoi init` records
`host_env=ci`, `device_type=server` and `roles=["automation"]`. On Linux
without `difft`, use `chezmoi apply --dry-run --use-builtin-diff` for preview.
