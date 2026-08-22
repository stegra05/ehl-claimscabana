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

### Where it differs from the analytic policy

Nowhere, as long as coverage is certain. At `p_covered = 1` the two agree within about 1% on
both `a` and `b`. The whole difference lives under coverage doubt, where the analytic rule
cuts `b` to 0 below `p_covered = 2/3` and the sampler keeps pricing:

| `p_covered` (`s = 0.2`) | analytic `a` | analytic `b` | MC `a` | MC `b` |
| ----------------------- | -----------: | -----------: | -----: | -----: |
| 1.0                     | 80.75        | 94.68        | 81.67  | 94.97  |
| 0.6                     | 80.75        | 0            | 81.67  | 90.88  |
| 0.3                     | 0            | 0            | 0      | 76.72  |

The reason is that an opponent's positive charge is itself evidence of coverage. With
`coverage_error = 0.1`, seeing a charge lifts `P(covered)` from 0.30 to about 0.79, past the
2/3 reject threshold. The analytic rule throws that evidence away.

**This rests entirely on `coverage_error`, which nothing fits.** It is a prior on
`models.Opponents`, not an estimate, and it is modelled as a symmetric flip. The payoff table
makes charging an uncovered item free for the issuer, so real opponents should over-charge
uncovered items more often than they miss covered ones. If so, a positive charge is weaker
coverage evidence than the model assumes and these limits are too permissive. Estimating it
from the fraud verdicts in `out/games.jsonl` is the prerequisite for trusting the third row.

### Benchmark

The first comparison put the two policies in different simulator slots, which was worth
several points on its own: teams drew from one shared RNG in field order. `simulate.py` now
gives each team a stream keyed by its name, so a result no longer depends on position or on
who else is in the field, and teams see a calibrated graded `p_covered` instead of a certain
0 or 1. Both were needed: the old harness could not represent the only situation in which
the two policies disagree.

Paired A/B, same team name (so the same stream) with only the policy swapped, 8 seeds of 80
rounds, net per matchup-item:

| team coverage error | analytic | monte-carlo | paired diff | se  |
| ------------------- | -------: | ----------: | ----------: | --: |
| 5%                  | 20.8     | 20.8        | +0.1        | 0.3 |
| 10%                 | 16.3     | 17.3        | +0.9        | 0.2 |
| 20%                 | 8.7      | 11.1        | +2.4        | 0.4 |

The gain is exactly where the theory says it should be and nowhere else. A team that is right
about coverage 95% of the time almost never lands in the doubt band (1.8% of items fall in
`[0.5, 2/3)`), so the analytic cutoff costs it nothing. As coverage gets harder the sampler
pulls ahead. The earlier "analytic 24.4, Monte Carlo 19.7" was a slot artifact and is
withdrawn.

Two reasons this is still not enough to switch the default. The simulator's `p_covered` is a
calibrated posterior, and ours is not (item 2 above), which is the assumption the sampler
leans on hardest. And `coverage_error` is a guess. Our reviewed-game coverage is 80 to 85 of
85 items (`docs/bench.md`), around the 5% row where the two policies tie. The sampled policy
stays behind `C2F_PRICING=monte-carlo` until it wins on the reviewed-game benchmark.

## Hidden Markov opponent model

`c2f/hmm.py` fits a two-state diagonal Gaussian HMM to the per-game charge and limit biases.
The hidden states represent persistent field regimes. State-specific opponent distributions
are mixed with the predicted next-game state probability.

It needs six games with at least 20 usable charge observations each. Before that, it returns
the existing exponentially weighted pooled fit. In the synthetic state-switch test, the
next aggressive charge bias is 0.25; the pooled estimate is -0.025 and the HMM forecast is
about 0.20. It remains opt-in through `C2F_OPPONENT_MODEL=hmm` until real game replay confirms
the gain.

Six observations is thin for two states, two means, two variances and a transition matrix,
and the failure mode is not graceful: one anomalous game becomes its own state, its transition
row is still the symmetric prior, and the forecast lands halfway between normal and anomalous.
Seven quiet games at `charge_bias = 0.1` plus one at 5.0 forecast 2.55. `forecast` therefore
returns None unless both states hold at least `MIN_OCCUPANCY = 2` expected games, and
`fit_hmm` keeps the pooled fit in that case.

## Optional rejection-feedback plugin

`c2f/reviewer_feedback.py` is a bounded post-processor for regimes where low price estimates
cause large wrongful-rejection penalties. It never changes the production charge `a`, never
turns a zero limit into exposure, and fades its limit uplift to zero as coverage approaches
the `2/3` rejection threshold. Two consecutive rejection-dominated games are required before
it acts, and the latest penalty-to-wrong-accept ratio sets a square-root response capped at
`2.5x`. It acts only on baseline limits between EUR 200 and EUR 500 and may add no more than
EUR 500 per item. The same trade must have at least three observations in the last two games,
with rejection penalties above wrong accepts. This blocks a global signal from expanding an
unobserved or fraud-dominated item category.

The committed games 1 to 19 provide one financially active walk-forward replay after all
gates. It improves the conservative score by EUR 1,038 with no negative activation. Games 20
to 26 were then inspected as an external block: the controller switches off after a
fraud-dominated game, and the EUR 200 to EUR 500 exposure window excludes their large wrong
accepts. One activation is not enough for automatic promotion, so the plugin remains opt-in
through `C2F_PLUGINS=adaptive-review` and logs every changed position and limit.

The controller also has a small global scout. After one rejection-dominated game it may raise
eligible limits by only 3%, capped at EUR 50, while waiting for the stronger same-trade gate.
Combined walk-forward replay on games 1 to 19 activates in five games, improves games 18 and
19 by EUR 207 and EUR 1,038, and has no negative game, for EUR 1,245 total gain.

## Optional fraud-shock brake

`c2f/fraud_shock.py` addresses the opposite failure mode: one very large acceptance limit can
dominate an otherwise stable round. A permanent EUR 3,000 cap was rejected because replaying
the current model would add EUR 8,373 of penalties on game 10. The guard instead keeps a
steady EUR 5,000 envelope, which has no negative game in current-model replay, and tightens it
to EUR 3,000 for one round after at least EUR 3,000 of wrongful accepts and a fraud-to-rejection
loss ratio of at least `5x`.

Game 26 supplied that shock signal with EUR 4,517 of wrongful accepts versus EUR 358 of
penalties. On game 27, the tightened cap would have rejected EUR 48,274.57 of observed
fraudulent charges and rejected no observed fair charge. After the larger game 27 shock the
brake remains armed for game 28, but the production model already used `b = 0` for every item,
so the plugin makes no change. It remains opt-in through
`C2F_PLUGINS=fraud-shock-brake`.

## Activation criteria

Enable either experiment in live play only when all of these hold:

- higher net on leave-one-game-out replay of `out/games.jsonl`;
- no additional coverage false positives;
- stable result across repeated samples or seeds, measured paired (same stream, one policy
  swapped) rather than across simulator slots;
- for Monte Carlo, `coverage_error` estimated from reviewed fraud verdicts rather than left at
  its 0.1 prior, since the whole difference in the policy depends on it;
- pricing time below 0.5 seconds at P95;
- opponent API work remains outside the critical submission window.

## Mathematical policy laboratory

`python -m c2f.policy_lab` now replays three candidates without importing them into the live
submission path:

- `contextual`: hierarchical residual correction by kind, value scale and high-value flag,
  with a conformal uncertainty radius and an OOD score;
- `robust_mc`: Sobol Monte Carlo with coverage-probability and median-bias uncertainty, plus
  a lower-tail income and upper-tail cost penalty;
- `contextual_robust`: both layers together.

Replay is strictly walk-forward. The candidate for game `g` is fitted only on reviewed games
before `g`. Issuer scoring gives no credit to speculative fraud income, while reviewer cost is
settled against the actual incoming fair/fraud verdicts. A policy is marked `promoted` only
after at least four out-of-sample games and 20 items, a positive 80% lower confidence bound on
paired gain, wins in at least 60% of games, and no large single-game drawdown.

The report is evidence, not a live switch. The live path remains unchanged until a teammate
reviews a promoted result and a separate integration PR adds the smallest proven candidate.
On a small paired synthetic check during implementation, robust Monte Carlo lost about 26 net
per matchup-item to the analytic baseline, so the gate correctly leaves it inactive. This is
why model complexity is never treated as evidence of improvement.

The only complete live estimate logs available locally were games 1, 2 and 12. A conservative
replay of their 37 items against public transaction-derived `t` bounds scored robust Monte
Carlo about +2297, -26 and +13869 versus the analytic baseline, respectively, for +16140 in
total. This is promising but not promotion evidence: three selectively available games are
below the four-game gate, counterfactual fraud income is not identifiable, and games 3 to 11
cannot be replayed without their original estimates or decrypted cases. The policy therefore
remains research-only.

`hmm.guarded_forecast` applies the same principle to market regimes. It needs ten game models,
at least three usable walk-forward forecasts, 10% lower prediction MSE than the exponentially
weighted pooled model, and a 60% win rate. Sparse, random or outlier-driven regimes return the
pooled model.
