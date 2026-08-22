# Research notes

Working ideas. Replace with decisions as we make them.

## Problem shape

Per line item we choose two numbers under uncertainty about `t` (fair value) and about opponents' `a` and `b`. Income and costs are decoupled, so the two sides can be optimized separately, except that both depend on our estimate of `t`.

## 1. Estimate `t`

Everything depends on a good posterior over `t` per line item. Candidates:

- Price tables for German trades (Handwerker, Bodenleger, Sanitär), e.g. unit rates per m² / lfm.
- LLM extraction of line items plus policy constraints (coverage, deductible, caps) from `policy.txt`.
- Consistency checks: quantities vs. damage description and photo (18 m² laminate for a whole living room is plausible, 180 is not).
- Use revealed `t` from past rounds to calibrate.

Output: a distribution for `t`, not a point estimate.

## 2. Issuer side (charge `a`)

Expected revenue = `a * P(a <= t) * P(opponent accepts a)`. Opponent acceptance depends on their `b`. Optimization problem over a single variable given our posterior over `t` and a model of opponents' `b`. Closed form or grid search, no LP needed here.

## 3. Insurance side (acceptance limit `b`)

Expected cost = payout if `a_opp <= b` plus (payout + penalty) if `a_opp > b` and `b < t`. Newsvendor-style: the penalty asymmetry pushes `b` above our median estimate of `t`. Again a one-dimensional problem given the posterior over `t` and the distribution of opponents' `a`.

## 4. Game theory

- Repeated game against the same opponents. Track every opponent's `a` and `b` per round and model them (aggressive pricer, conservative insurer, etc.).
- Equilibrium intuition: if everybody prices at `t`, nobody gains. Edge comes from a sharper `t` estimate and from exploiting opponents that are systematically off.
- Check whether opponents adapt to our behaviour; if yes, avoid being predictable on `a`.

## 5. Where LP fits

- If `a`/`b` are per invoice with a total constraint (e.g. policy cap), allocation across line items becomes an LP.
- Portfolio view: maximize expected net over all opponents subject to a risk budget on penalties.
- Otherwise keep to simple 1-D optimization; do not build an LP for its own sake.

## 6. Tooling under the 1-minute constraint

- Everything must run in well under 60 s: pre-built price tables, one LLM call max, precomputed opponent models.
- A CLI or tiny web UI: paste case, get recommended `a` and `b` with confidence, submit manually.
- Log every round (inputs, our submission, outcome) for calibration.
