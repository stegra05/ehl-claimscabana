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

With sloppy opponents (limits `log b_j = log t + N(lb, ls^2)`) the fraud term matters.
`charge()` integrates `a * [1{a <= t} + 1{a > t} * P(b_j >= a | t)]` over our posterior on a
grid. With the default cautious opponent model this stays within 1% of the fair-only rule.
Only with evidence of lax limits (`lb > 0` from logs) does it push `a` above the median.

## 3. Insurer: choose `b`

For an incoming charge `a`: accepting costs `a`, rejecting costs `1.5a * P(t >= a | a)`.

```
reject  iff  P(t >= a | a) < 2/3
```

Note the conditioning on `a`: the opponent's price is itself a noisy signal about `t`,
since they also estimated it. Model `log a = log t + X`, `X ~ N(cb, cs^2)` (`cb < 0` for
opponents that price below their estimate, `cs` their noise). Normal conjugacy in log space:

```
w   = s^2 / (s^2 + cs^2)
E[log t | a]   = mu + w * (log a - cb - mu)
Var[log t | a] = s^2 cs^2 / (s^2 + cs^2)
```

`P(t >= a | a)` is decreasing in `a`, so the rule is a single threshold `b`, closed form:

```
log b = mu - (z * sd + w * cb) / (1 - w),   z = Phi^-1(2/3) = 0.431,  sd = sqrt(Var)
```

Limits for median 1:

| our `s` | opponents (`cb`, `cs`) | `b/median` | comment                           |
| ------- | ---------------------- | ---------- | --------------------------------- |
| 0.2     | (0, inf)               | 0.92       | uninformative: prior 1/3 quantile |
| 0.2     | (0, 0.3)               | 0.90       | noisy field                       |
| 0.2     | (-0.05, 0.3)           | 0.92       | default in `models.Opponents`     |
| 0.2     | (-0.2, 0.2)            | 1.08       | careful, under-pricing field      |
| 0.2     | (-0.1, 0.1)            | 1.23       | precise fair field                |
| 0.1     | (-0.1, 0.1)            | 1.04       |                                   |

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

## 4. Simulation check and benchmarks

`c2f/strategies.py` holds five naive rules used as benchmarks, all on the same posterior:

| name     | `a`            | `b`            | idea                                  |
| -------- | -------------- | -------------- | ------------------------------------- |
| default  | 0              | 0              | submit nothing (the API default)      |
| median   | median         | median         | point estimate both sides             |
| margin   | 0.85 median    | 1.15 median    | fixed safety margin                   |
| quantile | 10% quantile   | 90% quantile   | low/high column of a price table      |
| greedy   | 1.3 median     | median         | overcharge, reject above own estimate |

`uv run python -m c2f.simulate`: 13 teams, 200 rounds, 8 items, 25% uncovered, true `t`
lognormal around 300, 5% coverage errors unless noted. Net per matchup-item:

| team                                   | net  |
| -------------------------------------- | ---- |
| model, `s = 0.10`                      | +71  |
| model, `s = 0.20`                      | +28  |
| model, fair only (no fraud term)       | +28  |
| model, tight opponent model            | +24  |
| model, true 0.20 but claims 0.30       | +22  |
| model, true 0.20 but claims 0.10       | +17  |
| margin                                 | +13  |
| quantile                               | -1   |
| median                                 | -20  |
| model, `s = 0.30`, 10% coverage errors | -36  |
| median, `s = 0.40`, sloppy             | -100 |
| greedy                                 | -129 |
| default                                | -245 |

Isolating the two error sources (same field):

| true `s` | coverage error | net  |
| -------- | -------------- | ---- |
| 0.15     | 2%             | +43  |
| 0.20     | 0%             | +32  |
| 0.20     | 10%            | +5   |
| 0.30     | 0%             | -14  |
| 0.30     | 5%             | -26  |

Conclusions for the pipeline:

- Profitability needs `s <= 0.2` and coverage errors around 5% or less. `s = 0.3` loses
  money against a competent field even with perfect coverage. The estimator, not the rule,
  decides whether we are profitable.
- Overconfidence costs more than over-caution (claiming 0.10 at true 0.20: -40%; claiming
  0.30: -22%). Hence `SIGMA_INFLATION = 1.5` on the LLM interval in `c2f/assess.py`.
- The fraud term adds nothing against this field; the fair-only variant is equal. Exploit
  only with evidence from transactions.
- A wrong tight opponent model costs 15%. Keep the cautious default until fitted.

## 5. Learning from rounds

Per round and item we expect to see at least our own settlement (paid or rejected, penalty
or not), possibly `t`, possibly opponents' `a` and `b` (leaderboard tabs "Transactions",
"Matchup"). In order of value:

1. Realized `t`: calibrate our estimator. Residuals `r = log t - log median_est`. Bias
   correction `mu += mean(r)`, spread `s = std(r)` per trade (split-conformal in log space:
   take the empirical quantile of `|r| / s_claimed` as an inflation factor). Five to ten
   items per trade are enough to fix the bias; that is worth more than any rule tweak.
2. Opponents' `a` and `b` with `t`: fit `cb, cs` (charge model) and `lb, ls` (limit model),
   per opponent, exponentially weighted (forgetting 0.8) so adapting opponents are tracked.
   Exploit only opponents with clearly `lb > 0`; otherwise play fair.
3. Only our settlements: rejections of our `a` at an opponent tell us `b_j < a`; penalties
   tell us `a <= t`. Coarse, but enough to detect whether we cross `t` too often
   (target `P(a > t)` around 5 to 10%, see table in section 2).

## 6. Coverage uncertainty

With `P(covered) = p`, the belief is `p * lognormal + (1 - p) * delta_0`.
Issuer: `E[income] = p * a * S(a)`, the argmax is unchanged, so `a` does not depend on `p`
but the decision to charge at all does: charging an uncovered item never costs us anything
directly (fraud that gets rejected pays 0), it only pays if an opponent is sloppy. So `a`
stays at the covered optimum whenever `p > 0`; set `a = 0` only if we are sure.
Insurer: `P(t >= a | a)` gets multiplied by roughly `p` (an uncovered item cannot have
`t >= a`), so reject when `p * P_cov(t >= a | a) < 2/3`. With `p < 2/3` reject everything:
`b = 0`. That is the asymmetry: doubt about coverage makes us a strict insurer and a
normal issuer.

## 7. What does not matter

- The cap `c >= 4t` only binds on fraud at more than 4x the fair value. Ignore.
- Correlated errors across items (same VAT mistake, same hourly rate) change the variance
  of our net, not its expectation. Scoring is total money, so we are risk neutral.
- Equilibrium computation. The field is heterogeneous and learnable; best-respond to it.
- An LP. Nothing couples the items unless a policy caps the total payout.

## 8. Optional adaptive fair policy

`c2f/policies.py` adds a shadow policy that uses the same calibrated posterior and opponent
model as the current strategy. The live submission does not change. Every run records the
candidate decisions in `shadow_adaptive_fair` so they can be evaluated before activation.

For the issuer, the default risk budget is `alpha_a = 1%`. A positive charge must satisfy

```
P(a > t) = (1 - p) + p F_positive(a) <= alpha_a
```

so the allowed positive-distribution quantile is
`q_a = 1 - (1 - alpha_a) / p`. If coverage uncertainty alone exceeds the budget, the only
feasible fair charge is zero. Otherwise the policy caps the existing charge at this lower
quantile. It rounds down to cents so rounding cannot violate the bound.

For the reviewer, the default fair-rejection budget is `alpha_b = 5%`. For items above the
existing coverage threshold, the limit is at least the quantile satisfying

```
P(t > b) = p [1 - F_positive(b)] <= alpha_b
```

or `q_b = 1 - alpha_b / p`. It rounds up to cents. This is a conservative fairness rule:
when `b >= t`, every fair incoming charge is accepted. A larger `b` can also accept more fraud,
so this policy prioritizes avoiding lawyer penalties over minimizing wrong-accept costs. Those
two errors cannot both be bounded from a posterior over `t` alone; balancing both requires the
observed distribution of incoming opponent charges.
