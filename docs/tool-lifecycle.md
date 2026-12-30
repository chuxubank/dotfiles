# Tool lifecycle

`home/.chezmoidata/tools.yaml` owns tool enablement, initialization, and cleanup.
Package declarations own installation; agent wiring belongs in
`home/.chezmoidata/integrations.yaml`.

## Initialization

A tool's `setup` list declares ordered initialization commands. Use it when the
CLI must own its configuration format or encrypted storage; prefer a managed
configuration file when chezmoi can safely own that file directly.

```yaml
tools:
  example:
    setup:
      - command:
          - example
          - config
          - set
          - credential
          - pass: {path: "<pass-entry>", field: "<field>"}
```

`command` is literal argv. The first string names an executable on `PATH`.
With `search_dirs`, the executable must be a relative path. The executor
searches only those directories in order, including paths inside app bundles.
A directory can start with `{home}/` or
use `{env: NAME, default: path}` to honor a nonempty environment override.

Arguments can be strings, `pass: {path, field}` references, `{arg, when}`
entries, or `source` paths. The executor includes `arg` only when all its runtime checks pass.
`missing` checks that a relative path is absent from every search directory
(or the home directory if none were specified). `json_equals` reads `file`
under `dir` and compares a top-level `key` with a string `value`. A missing
file or key skips the argument. Invalid JSON or a read error fails setup before
any command for that tool runs.

`source` is a path relative to the chezmoi source directory. It must stay
inside that directory: absolute paths, `..`, and symlink targets outside the
tree are rejected. The rendered script stores a content hash only, so editing
the file triggers setup without copying its body into the script or the
destination. At runtime the executor passes the resolved absolute path.

A step `when` uses the shared host conditions and is decided while rendering.
Steps that do not match are omitted. The tool's own `when` still decides
whether any of its setup is included. `optional: true` skips that step when
its executable is missing; a command that runs and fails still fails the tool.
Other inputs are still checked before the first command runs.

Do not put secret values in literal arguments. The shared executor resolves references
through `~/bin/pass-field` at runtime and rejects missing or empty fields.
Rendered scripts contain declarations and encrypted-entry hashes, not plaintext
credentials. Command output and exception details are suppressed because CLIs
may echo secrets. Tool names identify failures; diagnose individual commands
manually when necessary. Credentials passed as argv can still be visible to
local process inspection while the CLI runs.

`run_onchange_after_101_setup-tools.py.tmpl` runs after package setup. Only
enabled tools participate; CI skips setup entirely. Each tool's inputs and
executables are checked before its first command. Commands then run in order,
stopping that tool on failure while still attempting other tools. Commands have
a bounded execution time and must be noninteractive and idempotent. Interactive
account authorization is a separate manual step.

All declared setup shares one chezmoi success/retry unit, with no custom receipt
or checkpoint. Declaration, encrypted pass-entry, or source-file content changes
trigger setup. A failure returns nonzero, so the next apply retries all enabled setup commands,
including commands that previously succeeded. This is not an ongoing drift
repair mechanism: manually deleted configuration does not itself trigger setup.
Keep independently retryable package installation and downloads outside this
initialization phase; do not add per-tool setup scripts for declaration-shaped
configuration. Disabling a tool stops setup but does not implicitly erase its
credentials; cleanup requires an explicit declaration below.

`scripts/tests/tool-setup.py` exercises the shared executor with offline secret
readers and CLI stubs. Validation must not configure real accounts.

On macOS, [Kiri setup](../home/.chezmoidata/tools.yaml)
checks the selected Docker context after package installation. It switches an
orphaned `orbstack` selection to `kiri` and leaves other selections to Kiri's
normal setup rules. Kiri manages its login agent and CLI links. The shared
[environment](../home/.chezmoidata/environment.yaml) puts those links after
inherited commands. Setup skips shell profile edits and privileged DNS and
socket configuration.

OpenSpec is iv-only, and its bun package owner follows that switch. Setup runs
`openspec completion install` only on iv. The step is optional, so a missing
binary does not fail the other tools.

Infat is darwin-only. Setup runs `infat --config` with the ignored source file
`dot_config/infat/config.toml`. Chezmoi does not install that file into
`~/.config`.

Kiro CLI stays disabled. Its input-method install is a darwin-only setup step,
so it runs only on macOS and only after the tool is enabled. The shared
executor does not special-case these CLIs.

## Skills

`skills-sync` stores fetched skills in `~/.local/share/skills-store` (a private
store no agent scans) and links each skill only into the dedicated global
directory declared for each allowed agent in
`home/.chezmoidata/skills/agents.yaml`. `setup-skills` refreshes remote skills
weekly. If one source times out or matches no patterns, the next apply retries
that source and skips sources that already succeeded that week. Managed links
are repaired either way. Undeclared entries are removed only after every source
succeeds. `skills-sync update` and `apply --update` refresh on demand. A new
week, a provider config change, or a missing cache refreshes that source.
Local, Xcode, and Rex snapshots are copied on every setup run. A filtered
update refreshes only the selected skill's snapshot.
On a clean apply, any undeclared non-dot entry in an agent directory or
`~/.agents/skills` that is not protected by the optional `skills.external` list
is removed (unlinking symlinks without following them into external targets),
while dot-prefixed built-in directories such as `~/.codex/skills/.system` stay
untouched.

If two providers resolve the same installed skill name for one agent,
`skills-sync` reports the conflict and exits nonzero without overwriting links
or pruning undeclared entries. A provider may set `prefix` (kebab-case ending
in `-`) to namespace its skills; `skills-sync` materializes prefixed copies
under `~/.local/share/skills-store/prefixed/`, updates each `SKILL.md`
frontmatter `name:`, and rewrites cross-skill references among skills from the
same source repository or provider. Individual skills within a provider can
narrow target agents with `skills.<name>.enabled` or `disabled`.

On macOS, `skills-sync` follows the Homebrew `terminal-browser` launcher to
snapshot the installed skills. Codex gets its own variant. Other enabled agents
get the default. The snapshot survives a cask upgrade until the next sync.
Chezmoi disables the CLI's automatic skill registration. If you run
`terminal-browser setup` manually, decline skill installation to keep these links.

Rex embeds its skill in the CLI. `skills-sync` asks Rex to export it into a
cached project using its hook-free OpenCode target, then copies that snapshot
into the private store and links it to the enabled agents. Claude Code and
Codex load Rex session context through their hook files.

### Xcode skill snapshots

The native Xcode plugin is declared for Codex and Claude Code. The remaining
agents, including Antigravity CLI, use the Xcode provider in
`home/.chezmoidata/skills/providers.yaml`, which follows the active Xcode
selected by `xcrun`. Its resolved export path is part of the rendered
`skills-sync` manifest (and therefore the `setup-skills` onchange hash): after
switching or upgrading Xcode, the next apply refreshes the Xcode snapshot and
prunes retired skills. If the export is unavailable, including when its skills
directory contains no `SKILL.md`, the previous snapshot is kept while other
cleanup still runs. Enabling or disabling a configured agent updates the
rendered manifest and reconciles its links.

Skills are copied by the CLI into local agent storage, not into this repository. Codex and Claude Code use native marketplaces. Claude Code's declaration lives in `home/.chezmoidata/plugins/claude-code.yaml`. After enabling Claude Code and applying the configuration, install the Xcode plugin once with `claude plugin install xcode-integration@xcode` and approve the displayed `xcrun` command. Claude Code owns its installation and cache under `~/.claude/plugins/` and rechecks the approved source each session. Claude Code gets Xcode MCP from the plugin's `.mcp.json`; other clients use `home/.chezmoidata/mcp.yaml`.

## Package reconciliation

Package cleanup only runs after successful installation and a trustworthy
inventory; failed installs leave old packages and managed state intact for
retry. SDKMAN can bootstrap an empty or config-only directory, preserving
the managed configuration. Other incomplete installations must be repaired
or moved before retrying; they are never recursively deleted.

## Android SDK

`home/.chezmoidata/packages/android.toml` declares packages to install in the
shared SDK. Undeclared packages are preserved by default, including platforms
or emulators used by other projects. For a fully managed SDK, explicitly enable
`policies.prune_android_sdk` in the host's chezmoi configuration
(`[data.policies]`). Pruning runs only after installation succeeds and the
installed inventory confirms all declared packages. Available-only packages
are never removal candidates.

## Disabled-tool cleanup

`remove` lists chezmoi-managed files removed when a tool is disabled. `purge`
contains runtime cleanup entries, executed only when
`policies.purge_disabled_tools` is enabled.

On macOS that policy also passes `--zap` to `brew bundle --force-cleanup`.
Cleanup still removes casks that left the Brewfile when the policy is off.
Zap deletes the files named by each dropped cask and does not run for casks
that remain installed. Leave those paths in the cask; do not copy them into
`purge`.

### Path and command entries

Existing `purge` path strings keep their behavior: files go through
`.chezmoiremove`; trees ending in `/**` are moved to Trash by
`run_after_020_purge-disabled-tools.sh.tmpl`.

A command object moves its declared paths to Trash. When `command` is set, an
available uninstaller runs first for services, application files, and data. It
can coexist with ordinary path strings for independently cleaned data:

```yaml
tools:
  example:
    when: { enabled: false }
    remove:
      - ".example/config.yaml"
    purge:
      - command: ["{home}/.local/bin/example", uninstall, --full, --yes]
        when:
          enabled:
            os: [darwin, linux]
        env:
          EXAMPLE_HOME: "{home}/.example"
        paths:
          - ".example/**"
          - ".local/bin/example"
      - ".cache/example-downloads/**"
```

- `command`, when set, is a nonempty argv array, not a shell command.
  Arguments and environment values are literal; only a leading `{home}` expands
  to `HOME`. `env` supplies optional per-command overrides within a subshell,
  not inline shell assignments. Do not put credentials in these declarations.
  Omit `command` when moving `paths` to Trash is the whole cleanup.
- `when` uses the shared host-condition schema. The command runs only when its
  tool is disabled and its own condition matches. It also requires
  `policies.purge_disabled_tools`, unless the entry sets `always: true`.
  `always` does not ignore the tool switch or `when`, and it does not widen
  the path list.
- `paths` is a nonempty list of narrow home-relative cleanup targets. A trailing
  `/**` denotes a tree; its root must be absent after the command. Other globs
  and parent traversal are forbidden. Dangling symlinks count as leftovers.
- The same `paths` derive source-state ignore: `foo/**` ignores `foo`; an exact
  file ignores only that file, never its parent. This allows launchers in shared
  `.local/bin` without hiding unrelated commands. Ignore is independent of the
  command's platform condition and the purge policy.
- An available uninstaller runs first. A nonzero exit emits a warning with its
  status, but does not prevent declared path cleanup. Missing, dangling, or
  non-executable uninstallers simply skip this step; they are never reinstalled.
- Remaining declared paths are moved to Trash in all cases. Symlinks are moved
  themselves, never followed into shared skill sources. Success is determined
  by the final state: every declared path must be absent. Trash failure or
  leftovers fail apply and retry on the next run. If nothing remains, no Trash
  backend is needed. There is no permanent deletion fallback.
- `run_before_010_purge-disabled-tool-commands.sh.tmpl` executes command entries
  before chezmoi removes managed configuration. It runs on every apply, so a
  failed removal can retry on the next apply. Commands should be idempotent.
- Command-owned paths are never sent to `.chezmoiremove` or the generic
  directory purge, even on platforms excluded by the command's `when`.
  Independent string entries still run normally. Do not duplicate or overlap
  command-owned targets with string purges or another command's targets.
- `remove` retains its normal managed-file semantics. Use a command object's
  `paths` for shared-tree files; string `remove`/`purge` entries still derive
  their parent ignore and must be under tool-owned directories.
  `.chezmoiremove` does not remove an exact path that source-state ignore also
  covers, so shared-tree files are trashed instead of listed there.

Kiro CLI's input-method bundle and two `~/.local/bin` shims are exact paths
with `always: true` and a darwin `when`. Disabling Kiro trashes those three
paths on macOS even when the purge policy is off. `Library/Input Methods` and
`.local/bin` stay in place, including their other children. The paths are not
string purges and are not sent to `.chezmoiremove`.

Hermes declares `hermes uninstall --full --yes` inside `purge`; there is no
parallel `uninstall` field or tool-specific script.
If a skill installer has left `~/.hermes/skills` behind, cleanup moves the
declared Hermes tree and launcher paths to Trash even when the launcher is gone
or the uninstaller leaves files behind. It does not change skill installation
or incremental updates for other agents. File cleanup alone cannot stop
services or undo system changes the uninstaller would own; inspect warnings
when the uninstaller fails. When available, the official uninstaller permanently
deletes owned files; review its live scope with `hermes uninstall --dry-run`
before enabling destructive cleanup.

`schemas/tools.schema.json` validates YAML declaration types, required fields,
allowed keys, argv/env values, conditions, and path syntax. `make verify` runs
schema validation before rendering templates. Cross-entry path overlap remains
in `verify/model`; exact ignore/removal behavior remains in `verify/contracts`.
`scripts/tests/tool-purge.py` checks execution with offline uninstaller and Trash
stubs, including missing/dangling launchers, symlink safety, partial cleanup,
backend failure, and repeated apply. Validation never invokes real uninstallers
or trashes live files.
