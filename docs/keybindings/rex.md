# Rex keybindings

Rex replaces WezTerm and Luvus together: the Rex window is the terminal,
and a Rex session holds the mux tabs and panes. It does not use Zellij or
the shared `Ctrl+;` prefix.

There is no `~/.config/rex/init.lua`. Every shortcut below is the client
default.

Source: the Rex for Mac client. The full action list is the
[Mac actions reference](https://www.superlogical.com/rex/docs/reference/mac-actions.md).
`Super` is `cmd`. `Super+9` selects the last tab.

## Tabs and sessions

| Keys | Default | Current assignment | Status |
| --- | --- | --- | --- |
| `Super+T` | New tab | New tab | Unchanged |
| `Super+1…8` | Select tab 1–8 | Select tab 1–8 | Unchanged |
| `Super+9` | Select the last tab | Select the last tab | Unchanged |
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
| `Super+Shift+T` | Reopen the last closed pane | Reopen the last closed pane | Unchanged |
| `Super+Shift+[` | Previous tab | Previous tab | Unchanged |
| `Super+Shift+]` | Next tab | Next tab | Unchanged |

Rex has no session-index action, and `Ctrl+1…9` is not a tab binding, so
the Luvus `Ctrl+;` prefix is not added. `Alt+1…9` stays with the pane.
