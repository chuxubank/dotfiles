# Ghostty keybindings

Source configuration:
`home/dot_config/ghostty/config`

Ghostty owns the terminal window/tab layer. Ghostty's macOS defaults can be
listed locally with:

```sh
ghostty +list-keybinds --default
```

## Terminal tabs

| Keys | Default | Current assignment | Status |
| --- | --- | --- | --- |
| `Super+1…8` | Select terminal tab 1–8 | Select terminal tab 1–8 | Unchanged |
| `Super+9` | Select the last terminal tab | Select the last terminal tab | Unchanged |
| `Super+T` | Create a terminal tab | Create a terminal tab | Unchanged |
| `Super+W` | Close the current surface/tab | Close the current surface/tab | Unchanged |
| `Ctrl+Tab` | Select the next terminal tab | Select the next terminal tab | Unchanged |
| `Ctrl+Shift+Tab` | Select the previous terminal tab | Select the previous terminal tab | Unchanged |

## Deliberate unbindings

These bindings are removed from Ghostty so that the mux or pane layer can own
them. These rows are deliberate **Delete** operations from the terminal
defaults/previous allocation.

| Keys | Default / previous allocation | Current assignment | Status |
| --- | --- | --- | --- |
| `Super+Shift+T` | Terminal/mux tab command | Unbound; passed to the pane | **Delete** |
| `Ctrl+Shift+T` | Terminal/mux tab command | Unbound; passed to the pane | **Delete** |
| `Ctrl+Shift+W` | Terminal/mux close command | Unbound; passed to the pane | **Delete** |
| `Super+D` | Split the terminal surface | Unbound; kept free for the mux/pane layer | **Delete** |
| `Super+Shift+D` | Split the terminal surface | Unbound; kept free for the mux/pane layer | **Delete** |
| `Alt+1…9` | Terminal shortcut, if provided by the platform build | Unbound; Herdr selects workspaces | **Delete** |
| `Super+Alt+Arrow` | Terminal/mux pane command | Unbound; mux owns pane navigation | **Delete** |
| `Super+Ctrl+Arrow` | Terminal/mux pane command | Unbound; reserved for pane applications | **Delete** |
| `Super+[` / `Super+]` | Terminal tab navigation | Unbound; kept free for the mux layer | **Delete** |
| `Super+Shift+[` / `Super+Shift+]` | Terminal tab navigation | Unbound; kept free for the mux layer | **Delete** |

`macos-option-as-alt = true` enables the macOS Alt mapping.

## Mux usage inside Ghostty

For Herdr or Zellij:

```text
Ctrl+; → 1…9
```

The prefix and digit are separate key presses. Direct `Ctrl+1…9` is not the
configured mux-tab shortcut.
