# AGENTS.md

Rules for AI coding agents working in this repo. Humans follow them too.

- Hackathon repo, deadline Sunday 12:00. Working product first, polish second.
- Do not preserve backward compatibility. Remove obsolete paths instead of adding
  compatibility layers, fallbacks, or migrations.
- Choose the simplest implementation that fully meets the current requirement.
  No speculative abstractions, configuration, or indirection.
- Grow the system in layers: smallest version that works end to end, then add on
  top of a product that already works. Never trade a working product for
  unfinished complexity.
- Keep components modular and concerns separated.
- Prefer established libraries already in the project before adding new ones or
  writing your own implementation.
- Never commit secrets. API keys and credits go into `.env` (gitignored).
- All changes go through a pull request against `main`, reviewed by one teammate. Branch
  naming: `<firstname>/<topic>`.
- No em-dashes in prose or user-facing copy.
- Be terse: after an action, state what changed in three lines or fewer.

## Domain

QuantCo Claim to Fame: per invoice line item we submit a charge price `a` and an
acceptance limit `b`, both as gross total for the whole line item (never net,
never per unit). Uncovered items have fair value `t = 0`. Rules in
`docs/challenge.md`, pricing math in `docs/math.md`, references in `docs/research.md`, official text in
`docs/GAME_DESCRIPTION.md`. Read them before touching pricing logic.

## Latency constraint

One minute from case release to submission. Anything in the case pipeline
(decrypt, parse, LLM, pricing, submit) must finish within that 60-second window.
A 35-second assessment deadline leaves sufficient headroom for the remaining
steps. Keep enough time for the final submission.
