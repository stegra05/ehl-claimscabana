# Prediction failure analysis

## What can still go wrong

1. **The LLM ensemble is correlated.** Three calls to the same model reduce random spread,
   but they do not remove a shared policy or market-price mistake. Goods already vary widely
   between games, and a geometric mean cannot repair a systematic anchor.
2. **Coverage probabilities are not calibrated.** The live policy averages three subjective
   probabilities and then applies fixed thresholds. A value such as 0.7 has not been shown
   to mean that seven out of ten comparable items are covered.
3. **The analytic review limit conditions on coverage.** Once `p_covered` crosses 2/3, the
   closed-form rule behaves as if the item were certainly covered. That can make `b` too
   permissive close to the threshold and too abrupt on either side of it.
4. **The opponent fit assumes one stationary field.** Exponential forgetting adapts slowly
   when teams switch from 0/0 or conservative play to aggressive pricing. Pooling can produce
   a model that describes neither regime.
5. **Leaderboard observations are censored.** A rejected fraudulent charge has amount zero,
   so the fit cannot recover its original price unless another reviewer accepted it. Charge
   bias is therefore estimated from a non-random subset of transactions.
6. **Opponent fitting grows with the number of games.** It currently requests transactions
   for every earlier game before pricing. This should be cached or moved outside the live
   20-second path before the schedule becomes large.
7. **The simulator is only an approximation.** It fixes the fraud cap to `4t`, generates one
   synthetic field and does not reproduce the real coverage mistakes or regime changes.
   Improvements must ultimately be scored against reviewed games.

The fit also applied the service calibration shift to goods. This branch fixes the residual
calculation to use each item's recorded kind.

## Quasi-Monte Carlo policy

`c2f/monte_carlo.py` uses 4096 deterministic Sobol scenarios per item. Each scenario samples:

- whether the item is covered;
- its fair value when covered;
- whether an opponent misclassifies coverage;
- the opponent charge and acceptance limit.

It then searches for the charge with maximum expected issuer income and the review threshold
with minimum expected insurer cost. Eighteen items take about 0.04 seconds locally.

The first synthetic tournament comparison does not justify enabling it by default. Across
five seeds of 80 rounds, the analytic policy scored 24.4 net per matchup-item and Monte Carlo
scored 19.7. The sampled policy stays behind `C2F_PRICING=monte-carlo` until it wins on the
reviewed-game benchmark, not just the synthetic simulator.

## Hidden Markov opponent model

`c2f/hmm.py` fits a two-state diagonal Gaussian HMM to the per-game charge and limit biases.
The hidden states represent persistent field regimes. State-specific opponent distributions
are mixed with the predicted next-game state probability.

It needs six games with at least 20 usable charge observations each. Before that, it returns
the existing exponentially weighted pooled fit. In the synthetic state-switch test, the
next aggressive charge bias is 0.25; the pooled estimate is -0.025 and the HMM forecast is
about 0.20. It remains opt-in through `C2F_OPPONENT_MODEL=hmm` until real game replay confirms
the gain.

## Activation criteria

Enable either experiment in live play only when all of these hold:

- higher net on leave-one-game-out replay of `out/games.jsonl`;
- no additional coverage false positives;
- stable result across repeated samples or seeds;
- pricing time below 0.5 seconds at P95;
- opponent API work remains outside the critical submission window.
