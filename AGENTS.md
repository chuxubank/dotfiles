# Repository instructions

## Keyboard documentation

When changing keyboard shortcuts in the Ghostty, WezTerm, Herdr, or Zellij
configuration, update the terminal/mux summary in `README.org` and the
matching detailed reference in `docs/keybindings/` in the same change.
When changing Pi or OMP keybindings, update the in-pane summary in
`README.org`, the shared Emacs set in `docs/keybindings/agents/README.md`, and
the tool file (`agents/pi.md` / `agents/omp.md`). Include both the tool default
and the current assignment, and mark deliberate changes prominently. Treat the
configuration files as the source of truth and keep the summary concise.

Run `make verify` after modifying keyboard configuration or its documentation.

## Documentation and comments

Documentation describes workflows, rules, responsibilities, constraints, and
non-obvious reasons. Keep mutable configuration values in their owning data
or config files; point readers there instead of copying model assignments,
prices, versions, parameter values, or deployment details. Use placeholders
when an example is needed to explain syntax.

Keep each explanation in one authoritative place and link to it elsewhere.
Leave a comment out unless it says something the next lines do not: a local
constraint, an ordering rule, or why a call exists. When editing a document
or comment, remove redundant explanations and stale snapshots instead of
appending another layer. Update documentation when the process or rule
changes, not merely when a configured value changes.

## README

`README.org` stays a short map. When a summary is required, such as a
keybinding change, name the behavior and point at the file that owns it.
Leave filters, refresh periods, trust scopes, and version notes in that
file. An app or package that follows an existing install path does not get
its own heading.

## Template boundaries

Inline single-consumer rendering and transformation logic in its target
file, including `modify_` templates. Extract an `includeTemplate` only when it
serves multiple consumers or owns an independent contract worth testing. A
template that only forwards arguments, performs one local filter, or lightly
reshapes data for one target belongs at the call site.

## Chezmoi script retry boundaries

A `run_onchange` script is chezmoi's success-recording and retry unit. Split
independently retryable work into separate scripts by ecosystem or transaction
domain; keep ordered or dependent commands together. Put foundational, stable
work before slower or failure-prone work, because a failed script can prevent
later scripts from running in that apply. Prefer these native script boundaries
over custom checkpoint state. Validate changes by rendering each affected
template, checking its shell syntax and success/failure exit status, and running
`make verify`; do not invoke the real operations during validation.

## Homebrew tap trust

When adding a third-party formula or cask, declare its tap and scoped trust in
`home/.chezmoidata/packages/brew/taps.toml` in the same change, even when the
fully qualified package name would auto-tap it. Trust only the required items:
use `trusted.formula` / `trusted.cask` for one item, or `trusted.formulae` /
`trusted.casks` for multiple items; keep `schemas/packages.schema.json` aligned
with any newly used trust keys. Whole-tap trust requires an explicit reason.
Verify the rendered Brewfile includes both the package and its tap trust, then
run `make verify`; validation must not install packages or modify live trust.

## Tool-owned casks

A cask with `owner` follows that `tools.yaml` switch. The entry is the package
name and its owner. Host, disk, and OS limits belong on the tool. A cask with
no owner keeps its own `when`.

Verify the rendered Brewfile includes the cask only while that tool is enabled,
then run `make verify`; validation must not install packages.

## macOS app externals

Install a macOS app that Homebrew does not ship by adding an entry to
`home/Applications/.chezmoiexternal.toml.tmpl`, inside the existing darwin
block that excludes `host_env=ci`. chezmoi unpacks tar and zip archives into
`~/Applications`. When the upstream release is a DMG, mount it in that
entry's `filter` and emit a tar with `format = "tar"`. Use
`COPYFILE_DISABLE=1 tar` so symlinks stay symlinks and macOS does not add
pax headers. Following symlinks turns a framework into both a framework and
an app, and macOS then refuses to open the bundle. Set `exact` on a notarized
bundle: a refresh otherwise leaves removed paths in place and breaks the seal.
An external stays source state, so every apply restores the cached archive and
`exact` removes paths that archive lacks. When the app updates itself, render
the entry only while its bundle is absent. A weekly `refreshPeriod` then covers
a later reinstall, not the installed app. When chezmoi should keep replacing
the bundle, leave the entry unconditional and set a weekly `refreshPeriod`.
Render the external and run `make verify`; do not apply it while validating.

Do not add a `run_` script that downloads, mounts, or copies the app.

Only add an app to
`home/.chezmoiscripts/darwin/run_onchange_after_200_remove-quarantine.sh.tmpl` when
Gatekeeper blocks it with quarantine. Homebrew casks land in `/Applications`
and receive `com.apple.quarantine`. Application externals land in
`~/Applications` without quarantine, and recursive `xattr` fails on bundles
with read-only files such as `TuxGuitar.app`'s bundled JRE.

## External repo definitions

`home/.chezmoidata/path.toml` owns path strings only.
`home/.chezmoidata/repositories.yaml` maps those paths to git clone metadata;
add every managed git repository there rather than writing another external
template. `home/.chezmoiexternals/repositories.toml.tmpl` is the single
renderer. Keep entries in `path.toml` namespace/key order. Platform-, app-, or
file-specific non-git externals remain in their existing specialized files.
The rationale is in
`docs/adr/0004-repository-metadata.md`.

Private or host-specific repositories need a `when` condition that excludes
inapplicable hosts. The renderer uses the shared host-condition evaluator, so
use the same `when.enabled` / `when.disabled` schema as other data files.
chezmoi merges all externals into one namespace and a duplicated destination
is silently last-wins, so verify the rendered destinations are unique.

## LLM provider aliases

Pi and OMP name IV token surfaces the same way Codex and Hermes do.
`iv-codex` is the codex token, `iv-cc` is the cc token, and `iv` is the
default token's OpenAI surface. `iv-anthropic` is that same default token
on the Anthropic protocol and only serves `claude.fable`. The bundled
names `openai` and `anthropic` stay free for `/login`. `iv-codex` and
`iv-cc` are not bundled providers: each catalog is the enumerated IV list
plus models-dev metadata. OpenCode, Craft, and Claude Code use those same aliases. OpenCode and
Craft write their own provider objects. Claude Code has one endpoint, so
the selected alias is `iv-cc` or Magpie, not a registry. None of them
share Pi's `auth.json`.
An alias the tool does not ship has no bundled card to inherit.

Because our entries merge into the bundled catalog instead of replacing it, one
model id can exist on several providers and a bare id resolves against the
union, reaching a different provider with no error. Pin the provider on any id
more than one alias can serve. Pi's picker families stay unprefixed so every
copy stays in the picker. OMP pins the provider. The minimum release for a
family is its `llm.models` line, not the digits on the tool glob. Role and default
model refs stay qualified. Omit OpenRouter on pi, omp,
hermes, and opencode: `models: false` still injects the API key and enables
the bundled catalog, so a bare id can resolve there instead of IV or the
subscription fallback. Tools that actually route through it (goose, gptel)
keep the alias. The rationale is in
`docs/adr/0005-llm-provider-aliases.md` and
`docs/adr/0010-iv-codex-iv-cc.md`.

## OMP model roles

`default_models` in `home/.chezmoidata/llm/tools/omp.yaml` owns the role table, and
`home/dot_omp/private_agent/modify_config.yml` renders it into `modelRoles`.
Each role is a candidate list resolved by first surviving provider alias: lead
with an IV entry, which is company-funded and may spend effort freely, and
follow with the personal-subscription entry that applies off `iv`. Do not add a
`host_env` conditional to the template for this; the alias gating already
carries it. Role targets must also be listed in `enabled_models`, or the role
resolves to a model the picker cannot select.

`docs/llm/model-roles.md` explains role responsibilities and selection rules;
keep concrete assignments in the data file. Update that document only when
those rules change. Verify the non-`iv` tier explicitly — the working host
only exercises one branch:

```sh
chezmoi execute-template '{{- $c := includeTemplate "llm/tool-config" (mergeOverwrite (deepCopy .) (dict "tool" "omp" "host_env" "personal")) | fromJson -}}
{{ range $r, $m := $c.default_models }}{{ $r }}={{ $m }}
{{ end }}'
```

Prefer leaving a role unset over assigning what its fallback chain would reach
anyway; an assignment earns its place by changing the model or the effort.
Effort levels are per model, so a fallback cannot assume its IV sibling's level.
The rationale is in `docs/adr/0006-omp-model-role-tiers.md`.

## OMP catalog overlays

When `models: false`, OMP copies the models.dev card onto the exact model
id through `model-config/omp` (SuperGrok today). Keep list prices visible on
subscriptions: the catalog numbers are still the comparison the role table
uses. Do not add a field-allowlist or a $0 special case for subscriptions.
Effort-sibling copies take `cost`, so a live name or window is not replaced
by the first-party stem.

OMP's Cursor provider gets no overlay: its bundled catalog plus live
discovery already price every served id, including Fast lanes and context
SKUs (`grok-4.7-500k-fast`, `claude-opus-5-1m`). Overlaying models.dev
there replaced Cursor's windows with the vendor API's. Pi's `pi-cursor-sdk`
prices everything at $0, so `llm.catalogs.cursor`
(`home/.chezmoidata/llm/catalogs/cursor.yaml`) carries the Cursor rates Pi projects
onto its ids; Fast rates come only from `fast`. Cursor picker globs live on
`llm.providers.cursor.enabled_models`. Pi registers that alias only while
the plugin is enabled, so a disabled plugin writes neither the projected
ids nor those globs. The rationale is in
`docs/adr/0009-omp-models-dev-overlays.md`.

## Cursor Cloud specific instructions

`CI=true make verify` is the check on a cloud agent. `safe/pass` skips the
password store when `host_env` is `ci` or `cloud`, or when `CI` or
`GITHUB_ACTIONS` is set; GitHub Actions sets that, and a cloud VM does not.
Non-interactive `chezmoi init` records
`host_env=ci`, `device_type=server`, and `roles=["automation"]`. Render a
target with `chezmoi cat`. `make plan` calls `difft`, which this repo
installs with Homebrew; on Linux pass `--use-builtin-diff` to
`chezmoi apply --dry-run`. Leave `./install.sh` on `--install-only` and
leave `make apply` unused while validating: both install host packages and
externals.
