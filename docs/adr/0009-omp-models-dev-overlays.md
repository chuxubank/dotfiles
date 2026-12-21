# Overlay models.dev cards onto exact ids, including subscription prices

A personal subscription's live catalog often ships a bare id, a $0 cost
row, or no thinking ladder, so the picker shows an empty card. Treating those rows as "free because it is a subscription" and
stripping the price would hide the numbers the role table already uses as a
tiebreaker.

`models: false` providers that attach `data_set: models-dev` therefore get the
first-party card on the exact model id: name, thinking, window, list price,
and input modalities. There is no second path that copies only cost for
subscriptions. Effort-suffixed siblings and `model_override_prefixes` still
copy only `cost`, because those keys exist so a rate follows the stem — not
so a first-party name overwrites a live Fast lane.

Cursor is the exception. OMP's bundled Cursor catalog plus live discovery
already price every served id, Fast lanes and context SKUs included.
The models.dev overlay replaced those windows and long-context tiers with
the vendor API's and added ids Cursor does not serve, so OMP's Cursor
provider gets no overlay.

Pi still needs prices: `pi-cursor-sdk` discovers every model at $0.
`llm.catalogs.cursor` holds one entry per stem — standard `cost`, `fast`,
`pi_contexts`, `pi_default_fast` — with the standard rate falling back to
the models.dev card. Pi projects cost onto `pi-cursor-sdk` ids (`@window`,
`:fast`, `:slow`). It does not copy names, windows, or thinking ladders
onto those ids. A Pi Cursor candidate is not an OMP SKU: the SDK posts the
registry id plus context, reasoning effort, and fast as separate parameters.
Pi still cannot set Grok's reasoning effort; the thinking map forwards the default.

Fast rates come only from an explicit `fast` card; the standard rate is not
reused for them. These fields used to be three tables keyed in three
grammars plus per-tool copies of the provider list and picker globs; the
picker globs now live once on `llm.providers.cursor.enabled_models`.
