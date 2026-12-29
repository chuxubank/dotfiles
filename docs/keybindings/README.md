# Keybindings

These files document both the tool defaults and the current assignments in
this repository. The status column distinguishes additions, deletions, and
changes:

- **Add** — a new binding was introduced.
- **Delete** — a previous/default binding was removed.
- **Change** — an existing binding now performs a different action.

## Terminal and mux

1. **Terminal layer** — Ghostty and WezTerm own terminal windows and tabs.
2. **Mux layer** — Herdr, Zellij, and Luvus own workspaces, mux tabs, and panes.
3. **Prefix layer** — mux structural commands use `Ctrl+;` as the prefix.

Rex replaces the WezTerm terminal layer and the Luvus mux layer together.
It keeps the Rex client defaults and is not on the shared prefix. See
[Rex](rex.md).

- [Ghostty](ghostty.md)
- [WezTerm](wezterm.md)
- [Rex](rex.md)
- [Herdr](herdr.md)
- [Zellij](zellij.md)
- [Luvus](luvus.md)
- [Zsh and fzf-tab](zsh.md)

### Shared bindings

| Keys | Tool default | Current assignment | Status |
| --- | --- | --- | --- |
| `Super+1…9` | Terminal tab selection | Ghostty/WezTerm terminal tab selection | Unchanged |
| `Ctrl+Tab` | Terminal tab next | Terminal tab next | Unchanged |
| `Ctrl+Shift+Tab` | Terminal tab previous | Terminal tab previous | Unchanged |
| `Alt+1…9` | Terminal/pane input | Herdr/Luvus workspace selection | **Add** |
| `Ctrl+;` | Pane input / tool-specific | Herdr/Zellij/Luvus prefix | **Add** |
| `Ctrl+1…9` | Herdr/Zellij mux tab selection | No direct mux binding | **Delete** |
| `Ctrl+;` then `1…9` | No shared default | Herdr/Zellij/Luvus mux tab selection | **Add** |
| `Tab` | Open the standard Zsh completion menu | Open/select in the fzf-tab completion menu | **Change** |
| `<` / `>` | Insert literal characters outside completion | Select the previous/next fzf-tab group while its menu is open | **Add** |

See the tool-specific documents for the exact default and current binding
lists. “Default” means the upstream application default where it is available;
for Herdr it means the previous repository allocation because its built-in
bindings are version-dependent.

## In-pane agents

Agents run inside a pane and share one Emacs editor chord set. The shared set,
per-agent defaults, and the implementation differences are under
[agents/](agents/README.md).

- [Shared Emacs bindings](agents/README.md)
- [Pi](agents/pi.md)
- [OMP](agents/omp.md)
- [Antigravity CLI](agents/agy.md) — queue and newline only; not the Emacs set
