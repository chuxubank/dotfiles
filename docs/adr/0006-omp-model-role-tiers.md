# Tier OMP model roles by host through candidate lists

OMP model roles differ by host: an IV alias is company-funded, and a personal
subscription alias is not. One model id per role picks a single tier for every
host. That is what the earlier table did, so an IV machine spent a personal
subscription on company work. A host conditional in `modify_config.yml` would
put a second host-env table in the template and split the decision across two
files.

Roles take candidate lists. `llm/pick-model` selects the first entry whose
provider alias resolved on this host. When that alias has a model list, the id
must be in it, so a gateway that drops one upstream model continues to the next
candidate. An alias with no list still matches on the alias alone. IV aliases
carry `when.enabled.host_env: [iv]`, so an IV entry first and a subscription
entry second is both tiers in one list: on `iv` the IV entry wins, and
elsewhere it fails to resolve and the fallback takes over. This reuses the
mechanism `model` already used. The per-role tier choice stays next to the
role.

A role's effective model is not readable from the data file alone. It depends
on which aliases resolved. Assignments stay in
`home/.chezmoidata/llm/tools/omp.yaml`. `docs/llm/model-roles.md` states the
selection rules and does not copy the table. Verifying the non-IV tier needs
an explicit render (`chezmoi execute-template` with `host_env` overridden),
because the working host only exercises one branch.

Effort is part of the tier, not a global. IV entries may spend it, and a
personal fallback stays lower, so the same role can name a higher level on IV
than on a personal host. Effort levels are per model. A fallback cannot assume
the level its IV sibling uses. Read the model's own levels before copying one.

Leave a role unset when its native fallback already gives the intended model
and effort. An explicit assignment earns its place by changing the model or
the effort. `tiny` stays set beside `smol` only while it still does one of
those.

Where the catalog presents two models as equivalent, price is the tiebreaker
and it is not in the model name. The pairing follows output volume: the role
that emits the most tokens, `task`, takes the cheap-output model, and the role
that runs least often, `plan`, is where an expensive model is affordable.
Read the cost fields before assigning a role. Sibling models are not
interchangeable just because their capability rows are identical.
