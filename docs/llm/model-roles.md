# Model selection and OMP roles

## Sources of truth

- `home/.chezmoidata/llm/common.yaml`: shared model aliases, provider definitions, and compaction thresholds.
- `home/.chezmoidata/llm/tools/<tool>.yaml`: model candidates, effort, picker
  patterns, and (for OMP) static native `settings`, base
  `disabled_providers`, and optional per-profile `profiles.<name>.settings`
  overlays.
- `home/.chezmoidata/llm/paths.yaml`: directory prefixes for the launch
  wrappers.
- `home/dot_omp/private_agent/modify_config.yml`: native role rendering,
  dynamic provider/compaction policy, per-agent role assignments, and the
  `update.auto: false` wrapper guard.

Read those files for current assignments. This document describes how they
are selected, not a second copy of the model table.

## Selection order

Rendering and launch are separate. Rendering decides which aliases and
candidates exist. OMP's wrapper selects a complete configuration overlay;
other wrappers select a new session's model.

`llm/tool-config` renders in this order:

1. Merge provider references, then apply host conditions, owner switches,
   exclusions and protocol compatibility. The merge order is in
   [provider resolution](providers.md).
2. Expand shared model aliases in each candidate. A list-valued `llm.models`
   line expands in-place from newest to oldest, so candidate selection picks
   the latest release each provider serves. Bare scalar role entries (such as
   Claude Code's `default_models`) pick the newest release present in the
   selected provider's catalog when one is published, falling back to the first
   entry otherwise.
3. Keep the first candidate whose provider alias resolved. When that alias
   has a model list, the upstream id must be in it. `:effort` is not part of
   the id. An alias with no list, including a client that owns its catalog,
   matches on the alias alone. A missing cache is not an empty list.
   Rendering does not make a request and does not fail over when one fails.
4. The tool template writes that model into its native config.

An inherited provider only makes models available. Prefer it by placing a
qualified reference in the candidate list. Disabling that provider, or
dropping the id from its list, continues through the remaining candidates.

For a new session, the wrappers for `pi`, `opencode`, `grok-api`,
`agy-api`, `goose`, `copilot`, `codex-api`, `amp`, and `freehand` then choose
in this order (`grok`, `codex`, and `agy` stay on their native subscriptions;
`~/bin/grok`, `~/bin/codex`, and `~/bin/agy` only insert their approval bypass):

1. Argv that already selects a session: `--model` or `--provider`, resume,
   continue, session, fork, `--help`, `--version`, or a subcommand. The
   wrapper leaves it. OMP `acp` and `launch`, OpenCode `run` and `mini`,
   Grok `agent`, and Freehand `acp` are still new sessions. OpenCode's
   wrapper only intercepts `run` and `mini` (`--model` after either
   subcommand); the root TUI and every other subcommand pass through
   untouched. Freehand also leaves `--api-base` and `--api-key-env` alone.
   Goose inserts flags only after `session` or `run`. `agy-api` still passes
   `--settings` and exports credentials for the selected provider on non-help
   commands such as `models`.
2. A project pin. Pi reads `.pi/settings.json` `defaultModel`. No other tool
   has this pin.
3. The longest `paths.yaml` prefix that contains the startup directory.
   `grok-api` `--cwd` selects that directory; otherwise it is the
   working directory. `model` is the qualified id; each rule's `paths` groups
   directory prefixes sharing it.
   Entries are `path.toml` key lists; `[chezmoi, workingTree]` names this
   source checkout. The selected prefix uses the same provider and model-list
   checks as the tool default. If the client cannot use that rule, it takes
   its normal startup default, even when a broader directory also matches.
   Pi, OpenCode and `grok-api` use the qualified catalog key directly.
   Goose splits only the first slash into its native provider id and the
   intact upstream model id; custom providers use the reserved
   `custom_chezmoi_` namespace. Copilot selects the alias's BYOK endpoint.
   `codex-api` splits the same reference into `-c model_provider`, `-c model`,
   and `-c model_catalog_json` for that provider's pre-rendered catalog. The
   files are described in [providers.md](providers.md). Amp drops the `magpie`
   alias and passes the remaining id to `--model`, skipping directory rules for
   other connections. `agy-api` splits any resolved `google-generative-ai`
   alias into its `--settings` file, gateway credentials, and upstream
   `--model` id.
   Freehand splits the same reference into `--provider`, `--api-base`,
   `--api-key-env`, and `--model` for that alias's connection. Each wrapper
   inserts that tool's approval bypass unless argv already sets
   one. OpenCode's `--auto` is inserted after `run` unless `--auto`,
   `--yolo`, or `--dangerously-skip-permissions` is already present (the
   root TUI sets `session.permissions: "autoaccept"` in
   `~/.config/opencode/cli.json`). Goose sets `GOOSE_MODE=auto` only when it
   is unset. Pi and Freehand have no bypass flag. The flag list is in
   `llm/path-model-wrapper`.
   `exec` and `review` are new sessions; `exec resume` and `exec fork` are
   not. `-C` / `--cd` selects the directory. The desktop app does not use
   `codex-api`, so its picker stays on the rendered native provider.
   These native spellings belong to the adapters, not directory rules.
4. No matching prefix. Copilot, `grok-api`, `codex-api`, and `agy-api` still
   resolve their own candidate lists so they select a custom provider rather
   than falling back to native subscription defaults. Freehand still exports
   every connection key, and the rendered connection remains. The other
   wrappers pass no `--model`, so the rendered default remains.

These wrappers only select the primary model for a new session. The real
binary's absolute path skips the wrapper. So does a checkout outside
the prefixes, including `path.data.worktree`.

Bun upgrades OMP with the other global packages. `~/bin/omp` links to the
launcher under `~/.local/libexec/omp/bin`. OMP checks two levels above the
resolved executable for `manager.json`, so that manifest directs `omp update`
to Bun. The agent config disables background self-updates. Plugin upgrades
use OMP's own plugin commands.

Pi selects its primary model, session-title model, and web-search summary
model from separate lists in `pi.yaml`. Subagents inherit the session model.
OMP exposes
named roles to its call sites. Plugin enablement is separate from provider
resolution: an alias for an extension-backed provider does not load that
extension. Check `home/.chezmoidata/plugins/pi.yaml` when changing such
candidates.

## OMP role policy

The renderer builds `modelRoles.default` from the selected primary model and
effort, then adds `default_models`. It also writes that effort to
`defaultThinkingLevel`. Each role may have its own candidate list.
Automatic selection uses `default_aliases` (provider aliases available to default
and role selection), while `providers` remains the complete resolved alias map
for path rules and explicit selections. On personal hosts, IV is removed from
`default_aliases` unless the explicit `iv` profile is active; IV-only candidate
lists do not fall back to a personal provider. A role whose candidates all miss
a published model list is omitted. A missing cache is not a published list.

OMP's wrapper matches the longest `paths.yaml` prefix against the startup working directory (or `--cwd`) and loads the corresponding chezmoi-managed profile through `PI_CONFIG_FILES`. `--profile <name>` and `--profile=<name>` select that overlay instead when `<name>` is a profile in `omp.yaml`. The wrapper removes only those values before exec, so OMP does not also isolate agent state under the same name. Any other `--profile` stays on argv for OMP's own agent-state profile. A subcommand ends the scan, so `omp grep --profile …` remains a search. String-valued flags consume their next argument before that scan, even when the value looks like `--profile`. `--plan`, `--resume`, `--restore`, and `--session` do not consume a following flag. Bare `help` is recognized again after a selector is removed. Each named profile is rendered from the shared role projector (`llm/omp-profile`), which merges optional `profiles.<name>.settings` beneath the derived role, agent, and picker fields. The personal overlay writes `enabledModels` without IV, while the IV overlay omits `enabledModels`, inheriting the global IV+personal picker while setting IV roles and agent overrides. Unmatched directories use the global configuration. Overlays are process-local and do not write project configuration. Explicit CLI settings and later `--config` overlays retain native precedence. Directly invoking the binary bypasses directory selection.

| Role | Responsibility | Selection policy |
| --- | --- | --- |
| `default` | Primary session | General coding capability |
| `slow` | Thorough analysis and security review | Favor depth for infrequent work |
| `smol` | Prewalk and lightweight work | Favor latency and cost |
| `task` | Subagent execution | Balance capability against high output volume |
| `advisor` | Review the primary's changes | Prefer a different model family; avoid paying for unnecessary speed |
| `tiny` | Titles, memory and classification | Use only the effort the task needs |
| `judge` | Structured decisions such as automatic effort selection | Use a native System One model when Magpie is enabled. Otherwise leave the role to OMP. |
| `plan` | Architectural planning | Favor reasoning quality over price for infrequent calls |

The global role lists lead with company-funded IV candidates and retain
personal subscription candidates for hosts without IV. The personal directory
profile excludes IV aliases regardless of host. In the IV profile,
`role_only_providers` limits Magpie to `judge` during automatic selection.
Judgment inputs go through Magpie even in IV directories. A missing IV chat
model cannot trigger a switch to Magpie. Effort support is per model.
See [ADR 0006](../adr/0006-omp-model-role-tiers.md) for the global tier.

Leave a role unset when its native fallback already gives the intended model
and effort. Image inspection can fall through from the vision role to the
default role and active model, checking image support at each step. Commit
work can use the active model without a separate assignment.

`agent_models` in `home/.chezmoidata/llm/tools/omp.yaml` repeats the bundled
frontmatter model aliases. A null entry means that agent names no model and
follows the session model; the renderer omits it from
`task.agentModelOverrides`. Thinking level stays on the bundled frontmatter.
Named aliases still resolve through `modelRoles`. The model-cycle order is
`cycle_order` in `omp.yaml`; `modify_config.yml` writes it as `cycleOrder`.
Static native OMP preferences live under `settings` in `omp.yaml` (and
optional `profiles.<name>.settings` overrides), while `disabled_providers`
holds the static provider blacklist that `modify_config.yml` extends with
inactive `openai-codex` and `ollama` entries. `schemas/llm-policy.schema.json`
rejects derived keys (`modelRoles`, `defaultThinkingLevel`, `cycleOrder`,
`enabledModels`, `disabledProviders`, `update.auto`,
`compaction.modelThresholds`, `task.agentModelOverrides`) inside `settings`.

## Changing a selection

- Edit the owning tool data file, not generated agent config.
- Edit `paths.yaml` for a directory default. Do not copy the model into the
  wrappers.
- Qualify model references when multiple aliases can serve the same id.
  Bundled login names and custom aliases have distinct ownership; see
  [ADR 0005](../adr/0005-llm-provider-aliases.md) and
  [ADR 0010](../adr/0010-iv-codex-iv-cc.md).
- Keep selected models and role targets covered by `enabled_models`.
  Name the family and provider there. The minimum release is the `llm.models`
  line; see [Provider resolution](providers.md).
- Treat effort, context and Fast variants as provider-specific. Do not copy
  another client's SKU spelling or catalog window without checking its adapter.
  Catalog ownership is described in
  [ADR 0009](../adr/0009-omp-models-dev-overlays.md).
- Validate enabled and disabled provider branches, including the non-IV tier,
  then run `make verify`. Rendering must not make model requests or install tools.
