# WezTerm keybindings

Source configurations:

- `home/dot_config/wezterm/keys.lua`
- `home/dot_config/wezterm/wezterm.lua`

The upstream default list can be inspected with:

```sh
wezterm show-keys --lua
```

WezTerm owns terminal tabs and its own GUI/mux controls. Herdr and Zellij
receive mux commands after the `Ctrl+;` prefix.

## Terminal and pane defaults

| Keys | WezTerm default | Current assignment | Status |
| --- | --- | --- | --- |
| `Super+T` | Create a terminal tab | Create a terminal tab | Unchanged |
| `Super+W` | Close the current terminal tab | Close the current terminal tab | Unchanged |
| `Super+1…8` | Select terminal tab 1–8 | Select terminal tab 1–8 | Unchanged |
| `Super+9` | Select the last terminal tab | Select the last terminal tab | Unchanged |
| `Ctrl+Tab` | Select the next terminal tab | Select the next terminal tab | Unchanged |
| `Ctrl+Shift+Tab` | Select the previous terminal tab | Select the previous terminal tab | Unchanged |
| `Ctrl+Shift+Arrow` | Focus the WezTerm pane | Focus the WezTerm pane | Unchanged |
| `Ctrl+Shift+Alt+Arrow` | Resize the WezTerm pane | Resize the WezTerm pane | Unchanged |
| `Ctrl+Alt+"` / `Ctrl+Alt+%` | Split pane vertically/horizontally | Split pane vertically/horizontally | Unchanged |
| `Ctrl+1…9` | No direct WezTerm tab assignment in this version | Sent through; Herdr has no direct binding | Unchanged |
| `Ctrl+Shift+1…9` | Select terminal tab 1–9 | Select terminal tab 1–9 | Unchanged |
| `Super+Shift+T` | Create a default-domain tab | Create a default-domain tab | Unchanged |
| `Super+Shift+[` / `Super+Shift+]` | Select the previous/next tab | Select the previous/next tab | Unchanged |

## Deliberate overrides and additions

| Keys | WezTerm default / previous allocation | Current assignment | Status |
| --- | --- | --- | --- |
| `Super+[` / `Super+]` | Select the previous/next tab | Unbound; kept free for the mux | **Delete** |
| `Ctrl+R` | Reload configuration | Passed through for Pi and OMP history search. `Super+R` still reloads | **Delete** |
| `Ctrl+Shift+R` | Reload configuration | Passed through. The full mitsupi package uses it for Quick Look and todo refine; this install loads neither. `Super+R` still reloads | **Delete** |
| `Ctrl+Shift+F` | Search WezTerm scrollback | Passed through for Pi transcript search and the mitsupi file list. `Super+F` still searches WezTerm | **Delete** |
| `Ctrl+Shift+W` | Close the current terminal tab | Passed through for the pi-web-access activity list | **Delete** |
| `Ctrl+PageUp` / `Ctrl+PageDown` | Select the previous/next tab | Passed through for Pi's editor page scroll | **Delete** |
| `Super+Arrow` | No assignment | Passed through for Herdr pane focus, including while Herdr is disabled | **Add** |
| `Ctrl+Shift+P` | Command palette | Command palette (kept; cannot reach a Luvus pane) | Unchanged |
| `Ctrl+Shift+N` | Spawn window | Spawn window (kept; cannot reach a Luvus pane) | Unchanged |
| `Ctrl+Shift+B` | No assignment | Toggle window opacity | **Add** |
| `Ctrl+Shift+Alt+L` | No assignment | Open the WezTerm launcher | **Add** |
| `Super+Shift+P` | No assignment | Command palette (second chord) | **Add** |
| `Alt+Enter` | Toggle fullscreen | Passed through for Pi follow-up. Fullscreen is `Ctrl+Cmd+F` | **Delete** |
| `Ctrl+Shift+T` | Create a terminal tab | Passed through; no mux default or Pi plugin binding found | **Delete** |
| `Ctrl+Shift+Z` | Toggle pane zoom | Passed through; no mux default or Pi plugin binding found | **Delete** |
| `Ctrl+Shift+PageUp` / `Ctrl+Shift+PageDown` | Move the tab | Passed through; no mux default or Pi plugin binding found | **Delete** |
| `Ctrl+Alt+Shift+"` / `Ctrl+Alt+Shift+%` | Split pane vertically/horizontally | Passed through, so these shifted forms do not split. Mux splits use the prefix, not this chord | **Delete** |
| `Super+Ctrl+F` | No assignment | Toggle fullscreen (macOS; same as Ghostty) | **Add** |
| `F11` | No assignment | Toggle fullscreen (non-macOS) | **Add** |

## Mux usage inside WezTerm

For Herdr or Zellij:

```text
Ctrl+; → 1…9
```

WezTerm's direct `Ctrl+1…9` is not the mux-tab shortcut. If direct
`Ctrl+1…9` mux switching is restored later, the terminal/pane ownership must
be changed in both WezTerm and the mux configuration.
