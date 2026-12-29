# Antigravity CLI keybindings

Source configuration:

- `home/dot_gemini/antigravity-cli/modify_private_settings.json` (`queuedMessages`)
- `home/dot_gemini/antigravity-cli/modify_private_keybindings.json`

`agy` is not on the shared Emacs set. It matches Pi and OMP on the
message-queue contract (`Enter` steers, `Alt+Enter` queues) and on the
`Shift+Enter` / `Ctrl+J` newline. The upstream map is in the
[CLI reference](https://antigravity.google/docs/cli/reference#default-keybindings).

`queuedMessages` is `send-immediately`. While a turn runs, `Enter` delivers
after the current step. That is step-boundary steering, not `Esc`. Idle
`Enter` submits. `cli.enter` cannot be rebound.

`prompt.submit_alternate` moves from `Alt+M` to `Alt+Enter`, so one message
queues while a turn runs. `Alt+Enter` no longer inserts a newline;
`Shift+Enter` and `Ctrl+J` still do. There is no dequeue action, so `Alt+Q`
is not bound.

## Deltas from upstream

| Keys | agy default | Current assignment | Status |
| --- | --- | --- | --- |
| `Enter` | Submit; while working, queue | Submit; while working, steer | **Change** |
| `Alt+M` | Send one message the other way | Not bound | **Delete** |
| `Alt+Enter` | Newline (also `Shift+Enter` / `Ctrl+J`) | Queue one message while working | **Change** |
| `Alt+Q` | No assignment | Not bound (no dequeue action) | Unchanged |
