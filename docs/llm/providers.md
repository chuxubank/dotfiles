# Provider resolution

`home/.chezmoidata/llm/common.yaml` owns endpoints, credential references and
shared provider definitions. Tool files in `home/.chezmoidata/llm/tools/`
declare only their additions, overrides and model candidates. Read those
files for current values; generated agent configs are not the source of truth.

## Defaults and overrides

`llm/tool-config` resolves provider references in this order:

1. `llm.default_providers` (omitted or empty means no defaults).
2. `llm.default_provider_sets`, then the tool's `provider_sets`, in list order.
3. The tool's `providers` entries.
4. The tool's `exclude_providers`.

Defaults and tool references accept a list of provider names or an alias map.
List entries use the name as both alias and provider. Map entries can rename
a provider and override its options; nested options are deep-merged rather
than replacing the whole reference.

Exclusions name the **alias**, not the underlying provider, and win over all
other declarations. An empty tool `providers` list does not opt out of defaults.
Use `exclude_providers` for that.

The merged references then pass through:

- Provider host conditions, the `owner` tool switch, and a reference
  `plugin`. The alias is absent unless that plugin is enabled. An unknown
  plugin name fails rendering.
- The client's `supported_provider_types`. A provider has no `type`: the
  primary protocol is its first `api_types` entry, otherwise
  `openai-completions`. Later entries supply a compatible protocol when the
  client rejects the primary. An alias `type` pins the protocol and is never
  silently changed. Protocol ids are Pi's `KnownApi` names
  (`openai-completions`, `openai-responses`, `anthropic-messages`,
  `google-generative-ai`). `ollama` and `opencode` only select the model-list
  fetch. Adapters translate those ids into the client's own field.
- Per-tool provider policy, including the OpenRouter exclusion on Pi, OMP,
  Hermes and OpenCode. Defaults and sets cannot bypass it.

Shared provider sets apply to every configured client; adding a client must not
require copying the IV alias table. Host conditions and protocol compatibility
still gate each alias. Clients with a picker allowlist inherit the provider's
patterns. `*`, `**`, `alias/*` and `alias/**` do not admit the whole catalog.
A line in `llm.models` is either a single latest id or an ordered
`[newest, ..., oldest]` list while providers upgrade out of sync. Its oldest
entry is the picker and catalog floor for that stem; several lines on one stem,
such as the GPT lines, use the oldest so a newer sibling does not hide an older
current line. Those globs become that release and anything newer. A fetched
catalog also drops an id older than its matching line; an explicit `models`
list or `extra_models` entry is not filtered, and an id with no matching line
stays. A tool pattern names the family and, when it has a provider prefix,
which alias. Digits written on the pattern are not a second floor. A pattern
that names no family, such as `default`, stays as written. Registering a
provider still adds its families; it does not add older releases the floor
excludes.

Unknown provider or set references fail rendering. Disabled, incompatible or
excluded aliases do not contribute picker patterns; explicit patterns naming
those aliases are removed too.

Provider registration does not choose a default model. Model candidate lists
select the first resolved alias. A launch wrapper can replace that result;
the full order is in [model selection](model-roles.md).
`models: false` preserves the client's catalog; it does not disable the provider
or suppress credential injection.

## Gateway lifecycle

The Magpie entry in `home/.chezmoidata/tools.yaml` controls client registration,
not gateway installation or startup. The provider's `owner` follows that switch;
when disabled, its inherited alias disappears from resolved client config.
Upstream accounts and gateway deployment remain outside this repository.

Endpoint and credential construction belong to the provider definition:

- A literal `base_url` wins over an origin built from `public_scheme`,
  `public_prefix` and the `public_domain` credential reference.
- `llm/model-endpoint` adds the protocol-specific API path.
- `model_caches` and `home/.chezmoidata/path.toml` own model-discovery caches.
  Refresh validates the protocol's model-list shape before replacing a cache;
  failed or malformed responses preserve the previous file. Request diagnostics
  omit URLs, headers and response bodies.
  Pi/OMP preserve the endpoint's exact ids, limits, input modalities, reasoning
  levels and prices. Discovery normalizes these into the shared model format;
  endpoint metadata overrides vendor catalog data, then explicit per-model
  overrides win. Missing fields keep the renderer's fallbacks. Advertised
  per-token prices are converted to the clients' per-million-token unit.
  `extra_models` on a provider or alias appends unlisted upstream ids that the
  endpoint accepts without disabling discovery; discovered entries still win
  once the endpoint begins advertising them.
  For `anthropic-messages` rows, adaptive thinking (`thinking.mode:
  anthropic-adaptive` in OMP, `compat.forceAdaptiveThinking: true` in Pi and
  Pen) is derived from `reasoning_options`: models that declare `effort`
  without `budget_tokens` receive it automatically, while `model_overrides`
  still overrides per model.
- Clients with a command-based credential field use `pass-field`; other
  clients receive the resolved key in their private config.

Do not use Magpie's agent-config writer against files chezmoi manages. The
repo owns client rendering; Magpie serves requests behind the configured endpoint.

## Local backends and models

`home/.chezmoidata/llm/local.yaml` owns local inference backends, their
declared model lists, and any background `serve` target. Packages, services,
and local entries in `llm.providers` reference a backend through
`llm_backend`.

A backend is active on a host only when its host condition passes and at least
one declared model passes its own condition on that host. Backends with no
enabled models are omitted from package installation, background services, and
resolved client provider tables. A `serve` service stays disabled unless one
of its candidate models is enabled on that host; `service/services` appends
the chosen model and configured flags to the service argv.

Model reconciliation runs on `chezmoi apply` in two independent `run_onchange`
retry units—one for the HuggingFace cache shared by MLX and `llama.cpp`
backends, and one for Ollama—and is skipped on CI or hosts that do not satisfy
any backend's host condition. Both units pull missing declared models before
pruning undeclared entries so a failed download does not remove an existing
model before its replacement is cached. `hf_external` protects HuggingFace
repos owned by another enabled tool from cache pruning without pulling them.

## Client adapters

- **Aider** enumerates `<alias>/<upstream-id>` models in its private model
  settings. Each entry carries its own protocol, endpoint, credential and
  upstream id, so multiple gateways do not compete over global environment
  variables.
- **GPTel** registers one backend per resolved alias. `llm/tools/gptel.yaml`
  declares the menu names and model candidates; `llm/gptel-backends` turns
  an alias with a base URL into a `gptel-make-*` backend. Login aliases are
  skipped. A disabled alias drops its backend and leaves its candidate,
  which the updater skips. The API key stays in pass. `cat-gptel-backends`
  is a defcustom whose standard value is the local fallback set. custom.el
  sets that option's saved value to the resolved specs, and the module
  builds only those backends. Specs are literal data; `:auth` is the pass
  path and optional field, which the module turns into the backend key.
- **LispM** registers one backend per resolved alias that the candidate list
  names and that has a base URL. `llm/tools/lispm.yaml` declares the
  protocols and candidates; `llm/lispm-backends` turns them into Chat
  Completions or Messages base URLs. Login aliases and candidates whose
  alias is off are skipped. A static request-header map fails the render.
  The API key stays in pass. `cat-lispm-backends` is a defcustom whose
  standard value is nil, leaving LispM's own presets in place. custom.el
  sets the saved specs and `cat-lispm-backend`. Specs are literal; `:auth`
  is the pass path and optional field, which the module turns into the
  backend key. `lispm-model` stays unset so each backend keeps its own
  model.
- **Goose** gets one native custom-provider definition per alias. A dedicated
  `run_onchange` transaction writes and prunes only the reserved
  `custom_chezmoi_` namespace, leaving native and user definitions alone. The
  renderer translates the selected alias into that namespace and preserves the
  upstream model id. Authentication uses a command and discovery is dynamic.
- **Claude Code** has one active endpoint rather than a provider registry. An
  explicitly qualified model selects the provider; without one, the configured
  Anthropic alias or native login remains in control. Inheritance alone must
  not select an endpoint by map iteration order. Tier-model assignments must
  belong to the chosen endpoint too.
- **Codex** keeps one provider per session. Project config cannot select it.
  Each custom provider is a pre-rendered
  `~/.codex/model-catalogs/<provider>.json`. Codex does not filter a catalog
  by provider and an entry cannot choose an endpoint, so `model_catalog_json`
  is set only for custom providers. `llm/tools/codex.yaml` keeps
  `~/.codex/config.toml` (and Codex Desktop) on the native ChatGPT
  subscription with neither `model_provider` nor `model_catalog_json` (leaving
  Codex on its live built-in catalog), while still rendering
  `[model_providers.*]` for custom aliases; `~/bin/codex` only applies the
  approval bypass. `codex-api` uses `llm/tools/codex-api.yaml` and directory
  rules to set `model_provider`, `model`, and `model_catalog_json` to the
  selected provider's file. A repeated slug fails the render of the file that
  contains it.
  On hosts with Luvus enabled, the [Codex config](../../home/dot_codex/modify_private_config.toml)
  disables automatic daemon startup because Luvus keeps panes alive. Use
  `codex --no-daemon` to skip an already running server as well.
- **Copilot** has one BYOK endpoint per launch, not a provider registry.
  `llm/tools/copilot.yaml` selects it the same way as other tools. The `~/bin/copilot`
  wrapper exports `COPILOT_PROVIDER_BASE_URL`, `COPILOT_PROVIDER_TYPE`,
  `COPILOT_PROVIDER_WIRE_API`, and `COPILOT_PROVIDER_API_KEY_COMMAND`
  (`pass-field` with the alias's auth path). `COPILOT_MODEL` and `--model`
  are the upstream id. The key is not written into the script. Directory
  rules use the same qualified reference as the other clients.
- **Pen** is its own agent in `llm/tools/pen.yaml`. `~/.pencil/models.json` is
  that tool's provider map, read by the pi runtime bundled in the desktop
  app. The custom-provider form accepts `openai-completions`,
  `openai-responses`, and `anthropic-messages`. Each model keeps the
  discovered protocol, with its own base URL when that protocol is not the
  provider's. The file uses pi's model fields (`thinkingLevelMap`,
  `cost.tiers`) because that runtime rejects the OMP thinking field.
  `apiKey` stays a `pass-field` command. Saving a custom provider rewrites
  the file; the next apply restores the generated map. The app has no
  managed default-model field, so the candidate list is resolved by
  `llm/tool-config` and is not written into this file.
- **Pinky** keeps the phone-safety settings in the app.
  `llm/tools/pinky.yaml` selects one `openai-completions` model.
  `~/Library/Application Support/Pinky/settings.json` is a modify template:
  `PilotService`, `PilotModels.openai-compatible`,
  `PilotURLs.openai-compatible`, and the per-task limits
  (`PilotMaxSteps`, `PilotMaxMinutes`, `PilotMaxCost`) are replaced; every
  other key stays, including the API key, which is not in that file.
  The limits are the last entry of each Settings › Agents list. The
  candidate is the Magpie alias already stored against that service name.
  Another origin would keep the Magpie key and fail.
- **Grok Build** enumerates each compatible provider into local
  `model.<alias/upstream-id>` rows. `model_providers.<alias>` owns the endpoint
  and backend; named `auth_provider.<alias>` helpers call `pass-field` without
  changing native session auth. Discovery metadata supplies context and output
  limits. `llm/tools/grok.yaml` keeps `models.default` on the native
  subscription: the daemon catalog stem with `[fast=true]`. A `*-build-fast` suffix is
  not in that list, and a `[model.<id>]` row for an id the catalog does not
  list is registered as a custom proxy model, so the native default has no
  context-window table. `~/bin/grok` only applies the approval bypass; `grok-api`
  uses `llm/tools/grok-api.yaml` and directory rules with the same qualified
  catalog keys as Pi and OMP. Do not combine this with a global authenticated
  models endpoint: that mode ignores the local model tables. Rendering removes
  the former global endpoint and stale managed rows while preserving user
  entries.
- **Antigravity CLI (`agy-api`)** keeps `agy` and
  `~/.gemini/antigravity-cli/settings.json` on the Google account subscription,
  because `agy` ignores `customModelsConfig` while signed in and disables the
  account session when `modelProvider` is `gemini`. `~/bin/agy` only applies
  the approval bypass. Each `google-generative-ai`
  provider configured for `agy-api` renders a pre-built
  `~/.gemini/config/settings/<alias>.json` projecting its catalog into
  `customModelsConfig` with `gemini-api://models/<id>` and
  `TOOL_FORMATTER_TYPE_NONE`. `~/bin/agy-api` selects the provider and upstream
  model id from directory rules or `llm/tools/agy-api.yaml` (or
  `AGY_API_PROVIDER` when `--model` is supplied or skipped), passes
  `--settings` to that provider's file, and exports `GOOGLE_GEMINI_BASE_URL`
  and `GEMINI_API_KEY` from `pass-field` at launch.
- **Freehand** stores one connection per resolved alias in
  `~/.freehand/config.json`. The alias protocol is written as `openai-chat`,
  `openai-responses`, or `anthropic`; anything else is omitted. `api_key_env`
  is `FREEHAND_KEY_<ALIAS>`. The wrapper fills those variables from
  `pass-field` at launch and does not write the key. A directory rule passes
  `--provider`, `--api-base`, `--api-key-env`, and `--model`. `acp` is a new
  session; other subcommands are left alone. Freehand has no approval flag.
  The active connection's fields are also the flat settings new sessions
  read. A `gateway` object is removed because it would override those
  connections. `mcp_servers` is replaced from `mcp.yaml`. `projects` is
  per-repository trust. The template only adds entries; an explicit
  `untrusted` answer stays. The path set is in the modify template.

## Validation

Run `make verify` after changing provider data or renderers. Offline tests in
`scripts/tests/llm-providers.py` and `scripts/tests/llm-client-providers.py` cover
inheritance, exclusions, protocol negotiation, model routing, native rendering,
write failure/retry and cleanup. They do not invoke real auth helpers or gateways.

Native contracts: [Aider model settings](https://aider.chat/docs/config/adv-model-settings.html),
[Goose custom providers](https://github.com/aaif-goose/goose/blob/main/documentation/docs/getting-started/providers.md),
[Goose auth.command schema](https://github.com/aaif-goose/goose/blob/main/crates/goose-providers/src/declarative.rs),
[CC gateway protocol](https://code.claude.com/docs/en/llm-gateway-protocol),
[Magpie gateway protocols](https://github.com/yetone/magpie/blob/v0.1.1477/docs/integrating.md),
[Grok custom models](https://github.com/xai-org/grok-build/blob/main/crates/codegen/xai-grok-pager/docs/user-guide/11-custom-models.md),
[Grok per-model auth](https://github.com/xai-org/grok-build/blob/main/crates/codegen/xai-grok-shell/README.md#per-model-auth-providers),
[Freehand configuration](https://github.com/microsoft/FreeHand/blob/main/docs/config.md),
[Antigravity CLI settings](https://antigravity.google/docs/settings?tab=cli).
