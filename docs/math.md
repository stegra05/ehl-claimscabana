# Mathematical foundations

Everything below is per line item. `t` is the secret fair gross total, our belief about it is
lognormal: `log t ~ N(mu, s^2)`, `median = exp(mu)`, `s` is the log-space standard deviation
(`s = 0.2` means roughly +-20%). Code: `c2f/pricing.py`, check: `c2f/simulate.py`.

## 0. Payoff table, restated as costs

|                  | `a <= t` fair                 | `a > t` fraud                        |
| ---------------- | ----------------------------- | ------------------------------------ |
| `a <= b` accept  | issuer `+a`, insurer `-a`     | issuer `+min(a,c)`, insurer `-min(a,c)` |
| `a > b` reject   | issuer `+a`, insurer `-1.5a`  | nothing                              |

Two facts drive everything:

1. A fair charge is paid no matter what. The issuer's only risk is crossing `t`.
2. For the insurer, wrongful rejection costs `0.5a` on top of the `a` it owes anyway, while
   accepting fraud costs the full `a`. The asymmetry is 1:2, not 1:1.5.

Income and cost are separate sums, so `a` and `b` are independent decisions given the same
belief about `t`. No coupling between line items unless the policy caps a total.

## 1. Coverage: `t = 0`

Uncovered or unrelated items have `t = 0`. Then every `a > 0` is fraud and every `b > 0` pays
for nothing. Conversely a covered item with `b = 0` costs `1.5a` against every opponent.
A coverage error is worth roughly the whole item value, a price error a fraction of it.
Coverage is therefore a separate classification step with its own confidence; when unsure,
treat `P(covered) = p` as a point mass at 0 mixed with the lognormal (section 6).

## 2. Issuer: choose `a`

**Shipped rule, measured not derived.** `a = 1.00 * calibrated median` above the coverage gate
and `a = 0.75 * calibrated median` below it, both the argmax of settled net money over the
reviewed games (`uv run python -m c2f.backtest`, docs/decisions.md 41 and 42). The derivation
below is what that replaced and why it still frames the problem: it is correct, and it needs a
per-item spread we do not have. At the spread our medians actually have, 0.73, the revenue curve
is flat across a wide band and the LLM's own sigma carries no signal, so a grid solved per item
was fitting noise around a constant.

Two facts the derivation does not contain, and which move the answer:

- **Charging is free upside below the gate.** An uncovered item has `t = 0`, so any charge is
  fraud, and rejected fraud costs the issuer nothing. Charging 0 there is the most expensive
  habit available: +36878 of income over the 100 reviewed items below the gate simply from
  scaling the charge with the item instead of sending a flat 175 EUR.
- **A charge above `t` is not lost.** About a quarter of the field pays a charge at the item's
  own price level (26%, the fitted `r(a)` later in this section), which is why the measured
  optimum sits at the median rather than at the 0.78 the fair-only rule gives.

Expected income per opponent with limit `b_j`:

```
E[income](a) = a * P(t >= a) + E[min(a, c) * 1{a > t} * 1{a <= b_j}]
```

Against careful opponents the second term vanishes and the problem is monopoly pricing
against an unknown willingness to pay `t`: maximize `R(a) = a * S(a)`, `S = 1 - F`.
First-order condition `a f(a) = S(a)` (unit elasticity, Myerson's virtual value `a - S/f = 0`).
Lognormal has an increasing hazard rate, so the optimum is unique. Numbers for median 1:

| `s`  | `a*/median` | `P(a* > t)` | `E[income]/median` |
| ---- | ----------- | ----------- | ------------------ |
| 0.02 | 0.95        | 0.01        | 0.95               |
| 0.05 | 0.90        | 0.02        | 0.88               |
| 0.10 | 0.84        | 0.05        | 0.81               |
| 0.20 | 0.78        | 0.10        | 0.70               |
| 0.30 | 0.75        | 0.17        | 0.62               |
| 0.50 | 0.77        | 0.30        | 0.54               |

Read: with +-20% uncertainty we earn 70% of `t`, with +-5% we earn 88%. Halving `s` from
0.2 to 0.1 is worth +16% income. Estimation accuracy is the whole issuer game; the pricing
rule itself is a one-liner. The revenue curve is asymmetric: overshooting `t` loses the
whole item, undershooting loses the margin. Under model doubt, err low.

The fair-only rule is the right one only against a field that rejects everything above `t`.
The real field does not. Over games 1 to 6 the 199 fraud charges of all teams were paid by
3.0 of 16 reviewers on average, rising from 1.6 in game 1 to 4.1 in game 6. `c2f/accept.py`
fits what the field pays for a charge `a` above `t`, against the item's plausible value `m`:

```
r(a) = q * Phi((bias - log(a / m)) / sd)      q = 0.42, bias = +0.25, sd = 0.85
```

so 26% pay at the price level, 18% at 1.5x, 4% at 4x, over the 27 reviewed games (it was
q = 0.32 over the first six; the field keeps loosening). Two uses follow. It settles fraud
income in the benchmark and in `c2f/backtest.py`, which used to score every charge above `t`
as worthless. And it is why an item we believe is uncovered is charged at all: rejected fraud
costs the issuer nothing, so the expected income is `a r(a) > 0` for any plausible `a`.

What it does not do is set the charge directly. Feeding `r(a)` into a per-item optimiser was
tried and reverted: scaling `a` to `m` stacks the calibration shift on top of the fraud
incentive and pushes fair items over `t`, which on game 8 turned 11 fraud charges into 19 and
cost about 5700 net (docs/bench.md, decision 24).

**That result is superseded, and it is worth being precise about why.** Decision 24 measured a
rule that read `r(a)` per item and let it push the charge *above* the median. The shipped rule
does not: it charges the median itself above the gate and 0.75 of it below, so the fraud
incentive never moves the charge and the game-8 failure mode cannot recur. What the 27-game
settlement adds is that the *level* was too low, not that the direction was wrong. Decisions 41
and 42 carry the measurement; decision 49 carries how much of it survives out of sample.

## 3. Insurer: choose `b`

For an incoming charge `a`: accepting costs `a`, rejecting costs `1.5a * P(t >= a | a)`.

```
reject  iff  P(t >= a | a) < 2/3
```

The opponent's `a` is deliberately **not** used as a signal about `t`. It looks like one
(they estimated `t` too), and the closed form is tempting: model `log a = log t + N(cb, cs^2)`,
apply normal conjugacy, get `log b = mu - (z sd + w cb) / (1 - w)`. Fitted on real games that
rule blew up. The field is not one Gaussian around `t`, it is a mixture of teams charging well
under `t` and teams charging well over it, so the fitted `cb` landed at -0.86 (the average
charge is 42% of our median) and the rule then read every incoming charge as evidence for a
2.4x larger `t`. With the `1 / (1 - w)` amplification that lifted `b` above our own median,
and more uncertainty *raised* `b` instead of lowering it. See decision 27.

What is left is the honest quantile of our own belief, with the coverage mixture:

```
P(t >= b) = p_covered * P(t >= b | covered) >= 2/3
log b = log median - spread * Phi^-1( (2/3) / p_covered )
```

`spread` is not the sigma the assessment reports. It is the measured log error of our
medians, `c2f/calibrate.py`, rms of `log(t / median)` over every reviewed item with a
recovered `t` bound. Games 1 to 8: **0.76**, against a reported sigma of 0.4 to 0.5. The
posterior was overconfident by more than half, and the limit is where that costs money.

| `p_covered` | `spread` | `b / median` |
| ----------- | -------- | ------------ |
| 1.0         | 0.2      | 0.92         |
| 1.0         | 0.5      | 0.81         |
| 1.0         | 0.76     | 0.72         |
| 0.9         | 0.76     | 0.62         |
| 0.8         | 0.76     | 0.48         |
| <= 2/3      | any      | 0            |

The analytical rule is followed by a final tail invariant. For an item without an exact
document value, `b` is capped at EUR 3,000 after every optional post-processor. For an exact
stated value, the ceiling is the stated value plus the 1% margin. This is a threshold for each
incoming opponent charge, not an aggregate spend cap: several charges below the threshold can
still cost far more than EUR 3,000 on one item.

The EUR 3,000 constant is a retrospective circuit breaker, not a fitted Bayes parameter. Its
exact replay gain through game 31 is entirely game 27 and becomes zero when that game is
removed. Games 1 to 20 independently selected a nearby EUR 2,500 cap, which gained EUR
45,396.88 on games 21 to 31. No completed live submission has yet exercised the guard, and the
stated-value ceiling depends on the assessment finding the exact value correctly.

Backtest over games 1 to 8, leave-one-game-out, our `b` settled against every charge the
field actually sent us: 25693 EUR of review losses against 28243 for the shipped conjugate
rule and 30696 for rejecting everything. The old rule was **worse than blanket rejection**.

Expected insurer cost per fair opponent, relative to `t` (Monte Carlo, `s = 0.2`):

| opponents    | `b` = prior 1/3 q. | `b` = median | `b` = Bayes | `b` = prior 2/3 q. |
| ------------ | ------------------ | ------------ | ----------- | ------------------ |
| (-0.1, 0.1)  | 0.961              | 0.925        | **0.892**   | 0.902              |
| (-0.05, 0.2) | **0.669**          | 0.676        | **0.669**   | 0.703              |

The Bayes rule is never worse than the prior quantile and saves 7% against a careful field.
The fit of (`cb`, `cs`) is the only thing we learn from logs that changes `b`.

A common mistake (also produced by an LLM during research): using the newsvendor fractile
`1/(1+1.5) = 0.4`. That treats the reject cost as `1.5a` instead of the incremental `0.5a`.
The correct fractile is `0.5/(0.5+1) = 1/3`.

## 4. Settling a candidate against the real field

`c2f/backtest.py` is the authority for every pricing constant. For each reviewed item the
leaderboard brackets the truth, `t_lo <= t < t_hi`, so a candidate `a` and `b` can be settled
against the charges the field actually sent and received:

```
income   n * a * [ P(a <= t) + (1 - P(a <= t)) * r(a) ]
cost     per incoming charge x: x when x <= b, 1.5x when x > b and x was fair, else 0
```

`P(a <= t)` is 1 below `t_lo`, 0 above `t_hi`, log-linear between. `r(a)` is the fitted share of
reviewers that pays a fraud charge of that size (section 2). Calibration and field model are
refitted per game excluding that game, so a round is always priced by evidence from the others.

Two rules keep the harness from flattering itself, both added after it lied:

- **Bounds come from the other teams only.** Including our own charge in `t_lo` lets a policy
  raise the yardstick it is measured against.
- **An item nobody ever charged above is closed at `t_hi = 1.61 * t_lo`**, the geometric mean
  ratio where both bounds are known. Left open and credited half the income at any charge, every
  parameter that raised the charge scored better, which is what a broken objective looks like.

A third rule is a habit rather than code: when a sweep says a constant should move, check how
many items carry the effect. Raising the charge coverage gate to 0.7 measured +5385 and was
picked by 26 of 27 leave-one-out folds, but only 10 items sit in that band and two of them,
straddling a bracket boundary, are the whole gain. Folds are not independent when a handful of
items drive the result.

Over the 27 reviewed games: what we submitted nets -61812, the shipped policy nets +33324, and
an oracle that knows `t` nets +764543. The gap to the oracle is estimator accuracy; no pricing
rule closes it.

## 5. Simulation check and benchmarks

`c2f/strategies.py` holds five naive rules used as benchmarks, all on the same posterior:

| name     | `a`            | `b`            | idea                                  |
| -------- | -------------- | -------------- | ------------------------------------- |
| default  | 0              | 0              | submit nothing (the API default)      |
| median   | median         | median         | point estimate both sides             |
| margin   | 0.85 median    | 1.15 median    | fixed safety margin                   |
| quantile | 10% quantile   | 90% quantile   | low/high column of a price table      |
| greedy   | 1.3 median     | median         | overcharge, reject above own estimate |

`uv run python -m c2f.simulate`: 14 teams, 200 rounds, 8 items, 25% uncovered, true `t`
lognormal around 300, 5% coverage errors unless noted. Each team draws from a stream keyed by
its name, so its net does not depend on its position in the field, and sees a calibrated
`p_covered` rather than a certain 0 or 1. Net per matchup-item:

| team                                   | net  |
| -------------------------------------- | ---- |
| model, `s = 0.10`                      | +73  |
| model, `s = 0.20`                      | +27  |
| model, fair only (no fraud term)       | +25  |
| model, true 0.20 but claims 0.30       | +24  |
| model, Monte Carlo, `s = 0.20`         | +23  |
| model, tight opponent model            | +21  |
| model, true 0.20 but claims 0.10       | +14  |
| margin                                 | +3   |
| quantile                               | +3   |
| model, `s = 0.30`, 10% coverage errors | -24  |
| median                                 | -28  |
| median, `s = 0.40`, sloppy             | -88  |
| greedy                                 | -137 |
| default                                | -252 |

Ranking teams in one table is only valid across policies that differ a lot. Two teams with
different names draw different streams, so a gap of a point or two between similar policies is
sampling noise. To compare two policies, swap the strategy under one team name and keep the
seed: see the paired table in `docs/predictions.md`.

Isolating the two error sources, one team swapped against the same field, 6 seeds:

| true `s` | coverage error | net |
| -------- | -------------- | --- |
| 0.15     | 2%             | +47 |
| 0.20     | 0%             | +28 |
| 0.20     | 5%             | +22 |
| 0.20     | 10%            | +18 |
| 0.30     | 0%             | -11 |
| 0.30     | 5%             | -16 |

Same field, same seeds, varying what the team believes about itself:

| variant                   | net  | vs baseline |
| ------------------------- | ---- | ----------- |
| baseline `s = 0.20`       | 22.0 |             |
| claims 0.30 (over-humble) | 20.4 | -7%         |
| claims 0.10 (overconfident) | 15.0 | -32%      |
| tight opponent model      | 21.9 | -1%         |
| fair only (no fraud term) | 22.1 | +0%         |

Conclusions for the pipeline:

- Profitability needs `s <= 0.2`. `s = 0.3` loses money against a competent field even with
  perfect coverage. The estimator, not the rule, decides whether we are profitable.
- Overconfidence costs more than over-caution (claiming 0.10 at true 0.20: -32%; claiming
  0.30: -7%). Hence `SIGMA_INFLATION = 1.5` on the LLM interval in `c2f/assess.py`.
- Coverage errors cost far less when the estimate is calibrated: 5% to 10% wrong coverage
  calls cost 22% and 36% here, against near-total loss when a team is confidently wrong.
  Both coverage cutoffs already read `p_covered`, so an honest 0.6 is worth much more than a
  wrong 1.0. Calibrating the probability matters as much as getting the call right.
- The fraud term adds nothing against this field; the fair-only variant is equal. Exploit
  only with evidence from transactions.
- A wrong tight opponent model costs 1% here, less than the 15% measured on the old harness.
  Still keep the cautious default until fitted; the field is what makes this cheap.

## 6. Learning from rounds

Per round and item we expect to see at least our own settlement (paid or rejected, penalty
or not), possibly `t`, possibly opponents' `a` and `b` (leaderboard tabs "Transactions",
"Matchup"). In order of value:

1. Realized `t`: calibrate our estimator. Residuals `r = log t - log median_est`. Bias
   correction `mu += mean(r)`, spread `s = std(r)` per trade (split-conformal in log space:
   take the empirical quantile of `|r| / s_claimed` as an inflation factor). Five to ten
   items per trade are enough to fix the bias; that is worth more than any rule tweak.
2. Opponents' limits: how large a share of the field pays a charge above `t`, fitted over
   every fraud charge of every team (`c2f/accept.py`, section 2). This is the only opponent
   quantity worth modelling; their charges are a mixture, not a signal about `t` (section 3).
3. Only our settlements: rejections of our `a` at an opponent tell us `b_j < a`; penalties
   tell us `a <= t`. Coarse, but enough to detect whether we cross `t` too often
   (target `P(a > t)` around 5 to 10%, see table in section 2).

## 7. Coverage uncertainty

With `P(covered) = p`, the belief is `p * lognormal + (1 - p) * delta_0`.
Issuer: `E[income] = p * a * S(a)`, the argmax is unchanged, so `a` does not depend on `p`
above the gate. Below it the fair term is gone and only `a * r(a)` is left, which is finite
and positive: charging an uncovered item never costs anything directly (rejected fraud pays
0), so the charge is a flat 130 EUR rather than 0. Only a worthless item (median 0) stays 0.
Insurer: `P(t >= a | a)` gets multiplied by roughly `p` (an uncovered item cannot have
`t >= a`), so reject when `p * P_cov(t >= a | a) < 2/3`. With `p < 2/3` reject everything:
`b = 0`. That is the asymmetry: doubt about coverage makes us a strict insurer and a
normal issuer.

## 8. What does not matter

- The cap `c >= 4t` only binds on fraud at more than 4x the fair value. Ignore.
- Correlated errors across items (same VAT mistake, same hourly rate) change the variance
  of our net, not its expectation. Scoring is total money, so we are risk neutral.
- Equilibrium computation. The field is heterogeneous and learnable; best-respond to it.
- An LP. Nothing couples the items unless a policy caps the total payout.
