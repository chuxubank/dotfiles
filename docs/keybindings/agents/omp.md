# OMP keybindings

Source configuration:
`home/dot_omp/private_agent/modify_keybindings.yml`

Current Emacs chords are in the [shared bindings](README.md). OMP is an
in-pane application. User remaps live in `~/.omp/agent/keybindings.yml`.
The upstream default list is in OMP's
[keybindings.md](https://github.com/can1357/oh-my-pi/blob/main/docs/keybindings.md).
After editing, restart OMP or run `/hotkeys` to inspect the active chords.

OMP has no `tui.editor.historyPrevious` / `historyNext` actions. `Ctrl+P` /
`Ctrl+N` are added to `cursorUp` / `cursorDown`. `Ctrl+D` is upstream's
`app.exit`: with text in the draft the same chord matches
`tui.editor.deleteCharForward` and deletes; an empty composer exits.
`app.exit` stays unset. Double `Ctrl+C` still exits (clear first, exit
second). Session-picker `app.session.delete` is unchanged.

Model cycle moved to `Alt+N` / `Alt+P`, the Emacs next/previous pair, matching
the modifier hierarchy in the [shared bindings](README.md). `Ctrl+Shift+P` /
`Ctrl+Shift+N` stay WezTerm's command palette and new window. OMP decodes both
kitty CSI-u and modifyOtherKeys on input, so the shifted chord would arrive
intact — the move is key ownership, not an encoding limit. The `toUpperCase()
& 31` fold in OMP applies to its outbound chord encoder, not to input matching.

The replacements must be letters: OMP lists a rebound `alt+<symbol>` in
`/hotkeys` but never matches it. Verified by binding `app.model.select` to
`alt+u` (fires) versus `alt+.` (does not); `alt+shift+<letter>` fires too.
`Alt+P` is OMP's own `selectTemporary`, moved to `Alt+Shift+M` beside
`model.select` on `Alt+M`.

`steeringTarget` is `aside` (`modify_config.yml`), not upstream's `steer`.
While a turn runs, `Enter` answers on the side and steers only when that
answer must act; a double `Enter` sends straight to the agent. Idle `Enter`
submits. Pi still steers on one `Enter`.

Follow-up and dequeue match Pi. `Alt+Enter` queues a follow-up while a turn
is running; with nothing running it submits like `Enter`. Upstream treats an
unhandled `Alt+Enter` as a newline, so that fallback is gone — `Shift+Enter`
and `Ctrl+J` stay the newline chords. `Alt+Q` dequeues. `Ctrl+Q` /
`Ctrl+Enter` remain tool-approval chords; they no longer queue a follow-up.

`/tree` filter chords are `Alt+D/T/U/L/A` (default, no-tools, user-only,
labeled-only, all), hardcoded in the overlay rather than keybinding ids, so
`keybindings.yml` cannot remap them. Pi is rebound to the same Alt set; see
the [shared bindings](README.md).

## Deltas from upstream

| Keys | OMP default | Current assignment | Status |
| --- | --- | --- | --- |
| `Ctrl+P` | Cycle to the next scoped model | Previous line / prompt history | **Change** |
| `Ctrl+N` | No editor binding | Next line / prompt history | **Add** |
| `Ctrl+H` | No delete-backward binding | Delete character backward | **Add** |
| `Ctrl+R` | Search prompt history (editor); rename session (picker) | Reverse-search prompt history; rename on `Ctrl+Alt+R` | **Change** |
| `Ctrl+Alt+R` | No assignment (`Ctrl+R` renamed sessions) | Rename session | **Change** |
| `Ctrl+Shift+P` | Cycle backward | Not bound; kept by WezTerm | **Delete** |
| `Alt+N` | No assignment | Next scoped model | **Add** |
| `Alt+P` | Select a temporary model | Previous scoped model | **Change** |
| `Alt+Shift+M` | No assignment | Select a temporary model (was `Alt+P`) | **Add** |
| `Alt+Enter` | Newline (fixed fallback, also `Shift+Enter` / `Ctrl+J`) | Follow-up while working; idle submit | **Change** |
| `Ctrl+Q` / `Ctrl+Enter` | Queue a follow-up (also approve a tool call) | Tool approval only | **Change** |
| `Alt+Q` | No assignment | Dequeue the last queued message | **Add** |
| `Alt+Up` / `Shift+Up` | Dequeue a queued message | Not bound | **Delete** |
