# Rex keybindings

Rex for Mac is both the terminal and the mux. This repository does not
write `~/.config/rex/init.lua`, so every shortcut below is the client
default and the current assignment.

Source: the Rex for Mac client. The full action list is the
[Mac actions reference](https://www.superlogical.com/rex/docs/reference/mac-actions.md).
`Super` is `cmd`. Tab numbers are physical digit keys (`cmd+[Digit1]`),
so `Super+9` is tab 9, not Ghostty's "last tab".

## Tabs and sessions

| Keys | Default | Current assignment | Status |
| --- | --- | --- | --- |
| `Super+T` | New tab | New tab | Unchanged |
| `Super+1…9` | Select tab 1–9 | Select tab 1–9 | Unchanged |
| `Ctrl+Tab` | Next tab | Next tab | Unchanged |
| `Ctrl+Shift+Tab` | Previous tab | Previous tab | Unchanged |
| `Super+N` | New session | New session | Unchanged |
| `Super+K` | Change session | Change session | Unchanged |

## Panes

| Keys | Default | Current assignment | Status |
| --- | --- | --- | --- |
| `Super+D` | Split right | Split right | Unchanged |
| `Super+Shift+D` | Split down | Split down | Unchanged |
| `Super+Enter` | Split, best fit | Split, best fit | Unchanged |
| `Super+Alt+Arrow` | Focus the pane in that direction | Focus the pane in that direction | Unchanged |
| `Super+Shift+Enter` | Zoom pane | Zoom pane | Unchanged |
| `Super+W` | Close the focused pane, else the tab, else the window | Close the focused pane, else the tab, else the window | Unchanged |

Rex has no session-index action, and `Ctrl+1…9` is not a tab binding, so
the Herdr/Zellij/Luvus `Ctrl+;` prefix is not added. `Alt+1…9` stays with
the pane.
