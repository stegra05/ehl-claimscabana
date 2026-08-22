# Research notes

Derived from `docs/GAME_DESCRIPTION.md`. Replace with decisions as we make them.

## Problem shape

Per line item we need a posterior over `t` (fair gross total). Given that posterior, `a` and `b` are two independent one-dimensional decisions. Opponent behaviour only enters the issuer side (whether fraud would be accepted) and can be learned from round logs.

## 1. Coverage first

`t = 0` for uncovered items. For every line item decide: covered by `policy.txt`, related to `description.txt`, plausible quantity given description and images. If not covered: `a = 0`, `b = 0`. This is a classification task for an LLM with the policy and description as context. Errors here dominate everything else, so show the reasoning in the UI and let a human override.

## 2. Estimate `t` for covered items

`t` is what a claims expert would accept as gross total. Inputs: line item description, quantity, unit, German trade price ranges (Bodenleger, Sanitär, Maler, Elektro, Kfz), policy caps. Output: a distribution, e.g. lognormal with median and spread. Sources:

- Hand-built price table per trade and unit (EUR per m², lfm, h, piece) in a CSV we can edit during the event.
- LLM estimate as a second opinion, asked for low/median/high.
- Calibration from revealed `t` in past rounds if the API exposes it.

## 3. Issuer: choose `a`

Expected income per opponent: `a * [P(t >= a) + P(t < a) * P(b_opp >= a)]` (ignoring the cap).

- Against careful opponents `P(b_opp >= a)` is small for `a > t`, so maximize `a * P(t >= a)`. With a lognormal posterior this lands below the median; the tighter the posterior, the closer to it.
- Against opponents with systematically high `b`, pricing above our `t` estimate becomes profitable. Decide per opponent once we have logs. Until then: no fraud.
- Grid search over `a`, no solver needed.

## 4. Insurance: choose `b`

For an incoming charge `a`: accepting costs `a`, rejecting costs `1.5a * P(t >= a)`. Reject when `P(t >= a) < 2/3`. So `b` = the value where our posterior says `P(t >= b) = 2/3`, i.e. the **lower third quantile of `t`**. This is below the median: the 0.5a penalty is smaller than the full `a` we save by rejecting fraud. The decision is pointwise in `a`, so it does not depend on what opponents submit.

Sanity check with the example in the rules: `t = 100`, uniform posterior on [80, 120] gives `b = 93`. A charge of 100 would be rejected and cost 150 instead of 100, but charges of 110 and 120 are rejected for free. Whether that is right depends on how opponents actually price, so revisit once we see real `a` distributions.

## 5. Game theory

- Repeated game, same opponents every round. Log every opponent's `a` and `b` per item and per round.
- Rational opponents set `b` below `t`, so fair pricing is the safe baseline and fraud is only profitable against detectable sloppiness.
- Rational opponents price `a` just under `t`. Our `b` at the lower third quantile will wrongly reject some of those. If the leaderboard shows that most opponents price fairly, shift `b` up: the 2/3 rule assumes `a` is equally likely on both sides of `t`, which it is not if opponents are careful.
- Do not bother with equilibrium computation. Opponent modelling from logs is the whole game-theoretic content.

## 6. Where LP fits

Only if a constraint couples line items, e.g. a policy cap on the total payout. Then allocate the cap across items to maximize expected income. Without such a constraint everything is independent and an LP adds nothing.

## 7. Tooling under one minute

Pipeline: fetch key, decrypt, extract text from `invoices.pdf`, one LLM call for coverage plus price ranges, deterministic `a`/`b` from the posterior, show in the UI, human adjusts, submit. Target: proposal on screen within 20 seconds. Pre-warm everything: price table loaded, API key in env, model prompts cached.
