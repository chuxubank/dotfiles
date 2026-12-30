# Data validation boundaries

`make verify` validates source YAML/TOML against JSON Schema before running
resolver templates. Schema checks do not fetch model catalogs or credentials.

| Schema | Source | Contract |
| --- | --- | --- |
| `tools.schema.json` | `tools.yaml` | switches, setup commands (optional steps, host-gated steps, source arguments) and runtime conditions, cleanup paths/commands including policy-independent exact purges, plugin-upgrade argv, RTK cleanup policy |
| `packages.schema.json` | `packages/**/*.toml` | string/map packages, `owner` (not `tool`), package option types |
| `skills.schema.json` | `skills/*.yaml` | agents, external skills, provider groups, owners and conditions |
| `defaults.schema.json` | `defaults.yaml` | domains, keys, owners, gated values |
| `directories.schema.json` | `directories.yaml` | labels, homePath keys, host conditions |
| `environment.schema.json` | `environment.yaml` | static variables, PATH order around the inherited PATH (`pathPosition` defaults to `prepend`, with `append` for fallback tools), owners and conditions |
| `keyboards.schema.json` | `keyboards.yaml` | Karabiner device identifiers, `fnKeys`/`ignore`, preset names |
| `luvus.schema.json` | `luvus.yaml` | peer machine ids, SSH hosts, binary paths, hostnames |
| `path.schema.json` | `path.toml` | `personal`, `workspace`, `tool`, `data`, `cache` path maps |
| `policies.schema.json` | `policies.yaml` | boolean or conditioned host-wide policy switches |
| `plugins.schema.json` | `plugins/*.yaml` | providers/marketplaces, Pi npm trust, mitsupi resource filters |
| `llm-policy.schema.json` | `llm/*.yaml`, `llm/tools/*.yaml`, `llm/catalogs/*.yaml` | provider defaults/refs, protocol capabilities and exclusions; no direct OpenRouter provider on Pi, OMP, Hermes or OpenCode |
| `integrations.schema.json` | `integrations.yaml` | integration declaration structure |
| `plugin-managers.schema.json` | `plugin-managers.yaml` | plugin lifecycle manager structure |
| `mcp.schema.json` | `mcp.yaml` | MCP providers, stdio/http/sse execution fields, secret/env refs, owners and conditions |
| `repositories.schema.json` | `repositories.yaml` | git external paths, URLs, refresh periods, fork upstreams, owners and conditions |
| `services.schema.json` | `services.yaml` | service argv/env value shapes, brew mode, logrotate, owners and conditions |
| `tailscale.schema.json` | `tailscale.yaml` | tailnet domain, SSH aliases, usernames, ports |
| `vicinae.schema.json` | `vicinae.yaml` | Vicinae settings, per-OS overlays, provider/entrypoint overrides, store extensions |
| `workspaces.schema.json` | `workspaces.yaml` | workspace/tab/pane layouts, launch specs, conditions |
| `ci-apply-targets.schema.json` | `.github/ci-apply-targets.toml` | CI apply OS targets and glob path-routing rules |

`llm-policy` is intentionally a policy overlay, not a schema for all model
metadata. It allows unrelated catalog fields and providers. Effective provider
resolution also rejects OpenRouter inherited through defaults or sets for those
four tools; `scripts/tests/llm-providers.py` checks that policy and the
[default/override/exclusion behavior](llm/providers.md) offline. Package options
share one declaration shape across ecosystems; this does not prove a particular
package manager accepts every option.

YAML files with full schemas carry a `yaml-language-server` schema comment.
Schemas reuse the shared host-condition definitions; skill, plugin, and MCP
conditions also accept `tool` because it identifies the target agent, not the
owner.

Keep the following outside static schema checks:

- Cross-file references: an `owner` must name a declared tool; integration
  targets must exist and their paths must stay inside the agent root.
- Relationships between values: command cleanup and string cleanup must not
  overlap; workspace panes must resolve to one root.
- Resolver and rendering behavior: host filtering, provider resolution, exact
  ignore scope, model overlays, and platform path conversion.
- Execution behavior: failure propagation, partial cleanup detection, retry,
  literal argument handling and idempotence. Test with offline stubs only.

`verify/model` owns merged-data semantic checks; `verify/contracts` tests
resolver behavior with fixtures. Neither repeats field/type validation already
owned by a schema. The integration semantic checker remains authoritative for
its cross-file references and path containment.
