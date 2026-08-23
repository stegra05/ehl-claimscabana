# Mathematical foundations

Everything below is per line item. `t` is the secret fair gross total, our belief about it is
lognormal: `log t ~ N(mu, s^2)`, `median = exp(mu)`, `s` is the log-space standard deviation
(`s = 0.2` means roughly +-20%). Code: `c2f/pricing.py`, check: `c2f/backtest.py`.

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

### 2.0 What "the median" is

The charge rule multiplies one number per line, and that number is not the plain median of the
four voices. Three of the four are Gemini calls sharing a prompt and a price table, so a median
of four is the geometric mean of the two middle Gemini values and the blind Luna voice can only
ever displace one of them downwards: where the voices disagree, the median discards the one
independent opinion. `c2f/assess.point_estimate` therefore collapses them as

```
spread = max(voice) / min(voice)
escalate  iff  spread >= 1.4 on a line worth >= 600 EUR, or spread >= 2.0 below that
              -> geometric mean of the two highest voices
trim      iff  covered, middle < 100 EUR and spread <= 1.2  ->  0.85 * middle
otherwise      the median of the log medians
```

The asymmetry follows the measured shrinkage: over games 54 to 78 the geometric mean of
`a / t_mid` runs 1.70 below 60 EUR, 0.80 in the 60 to 200 band, 0.79 from 200 to 600 and 0.52
above it. So expensive lines escalate on a smaller disagreement, and tightly agreeing cheap
lines are agreeing on a price-table row rather than on evidence and get trimmed back under `t`.
The trim is gated on coverage: below the gate `t = 0` by assumption, every charge is fraud by
construction and there is no threshold to stay under.

Settled walk-forward (`c2f.price_sweep` through `c2f.backtest`): +69,133 over games 54 to 65,
+22,110 over 66 to 78, +92,576 over 54 to 82, with the estimator slope moving 0.79 to 0.86. With
fraud income forced to zero the same three are +66,479, +20,377 and +88,181, so the result does
not rest on the modelled part of the settlement. One line, game 62 position 1, is 56% of the
total: the honest out-of-sample figure is the +22,110 on the half of the window without it,
about +1,700 a game. Leave-one-game-out over 54 to 81 nets +90,544 and picks an escalating rule
in 27 of 27 folds, so the direction is not in doubt and the magnitude is. Both thresholds sit on
a flat plateau (1.2 to 1.6 above the cutoff, 2.0 to 3.0 below it) and are stated at its middle.
What does not work, settled the same way: a flat multiple at any level, the plain maximum of the
voices, Luna alone, the Gemini median alone, and a power transform of the median. Decision 62.

### 2.1 The level

**Shipped rule, measured not derived.** `a = 1.00 * calibrated median`, above the coverage gate
and below it alike, the argmax of settled net money over the reviewed games
(`uv run python -m c2f.backtest`, docs/decisions.md 41, 42 and 61). Below the gate `t = 0` by
assumption, so the charge is fraud by construction and rejected fraud is free: there is nothing
for a haircut to buy. The derivation below is what that replaced and why it still frames the
problem: it is correct, and it needs a per-item spread we do not have. At the spread our
medians actually have, 0.73, the revenue curve is flat across a wide band and the LLM's own
sigma carries no signal, so a grid solved per item was fitting noise around a constant.

Two facts the derivation does not contain, and which move the answer:

- **Charging is free upside below the gate.** An uncovered item has `t = 0`, so any charge is
  fraud, and rejected fraud costs the issuer nothing. Charging 0 there is the most expensive
  habit available: +36878 of income over the 100 reviewed items below the gate simply from
  scaling the charge with the item instead of sending a flat 175 EUR.
- **A charge above `t` is not lost.** About a quarter of the field pays a charge at the item's
  own price level (25%, the fitted `r(a)` later in this section), which is why the measured
  optimum sits at the median rather than at the 0.78 the fair-only rule gives.

Expected income per opponent with limit `b_j`:

```
E[income](a) = a * P(t >= a) + E[min(a, c) * 1{a > t} * 1{a <= b_j}]
```

Against careful opponents the second term vanishes and the problem is monopoly pricing
against an unknown willingness to pay `t`: maximize `R(a) = a * S(a)`, `S = 1 - F`.
First-order condition `a f(a) = S(a)` (unit elasticity, Myerson's virtual value `a - S/f = 0`).
The lognormal has an increasing *generalized* failure rate `a f(a) / S(a)` (Lariviere 2006), so
the revenue curve is unimodal and the optimum unique. Its plain hazard rate is not monotone, it
eventually falls, which is why the argmax below turns back up at `s = 0.5`. Numbers for median 1:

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
r(a) = q * Phi((bias - log(a / m)) / sd)      q = 0.40, bias = +0.28, sd = 0.87
```

so 25% pay at the price level, 18% at 1.5x, 4% at 4x, over the 87 reviewed games (it was
q = 0.32 over the first six and 0.42 over the first 27; the field loosened early and has since
held). Two uses follow. It settles fraud income in the benchmark and in `c2f/backtest.py`,
which used to score every charge above `t` as worthless. And it is why an item we believe is
uncovered is charged at all: rejected fraud costs the issuer nothing, so the expected income is
`a r(a) > 0` for any plausible `a`.

What it does not do is set the charge directly. Feeding `r(a)` into a per-item optimiser was
tried and reverted: scaling `a` to `m` stacked the calibration shift (removed in decision 60) on top of the fraud
incentive and pushes fair items over `t`, which on game 8 turned 11 fraud charges into 19 and
cost about 5700 net (decision 24).

**That result is superseded, and it is worth being precise about why.** Decision 24 measured a
rule that read `r(a)` per item and let it push the charge *above* the median. The shipped rule
does not: it charges the median itself and never more, so the fraud incentive never moves the
charge and the game-8 failure mode cannot recur. What the 27-game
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
recovered `t` bound. Games 1 to 8: **0.76**; over the 87 reviewed games it is **0.73**, against
a reported sigma of 0.4 to 0.5. The posterior is overconfident by more than half, and the limit
is where that costs money.

| `p_covered` | `spread` | `b / median` |
| ----------- | -------- | ------------ |
| 1.0         | 0.2      | 0.92         |
| 1.0         | 0.22     | 0.91         |
| 1.0         | 0.5      | 0.81         |
| 1.0         | 0.76     | 0.72         |
| 0.9         | 0.76     | 0.62         |
| 0.8         | 0.76     | 0.48         |
| <= 2/3      | any      | 0            |

**Two clamps collapse that table, and in production no row of it survives.** The spread the
rule uses is capped at `SPREAD_CAP = 0.22`, so the measured 0.73 never binds: at the honest
spread the limit would sit at 0.72 of the median and reject fair charges from half the field,
which is the 1.5x penalty we are trying to avoid. That leaves the second row, 0.91 of the
median. Then `b` is floored at our own charge, and since the charge above the gate is the median
itself, that floor binds on every covered line and lifts 0.91 back to 1.00. What ships is

```
b = 0                       when median = 0, or p_covered <= 2/3
b = stated value * 1.01     when the documents state the value
b = median                  otherwise, bounded by a stated policy ceiling * 1.01
```

The quantile only survives where a stated ceiling holds the charge below the median, and in
`c2f/scoreboard.py`, which replays the same function with the thresholds swept. Rejecting a
charge we would have sent ourselves was never defensible, and the floor is worth 1,458 EUR of
review cost over the reviewed games. The honest reading is that the insurer rule has become
"accept up to our own price", and that the quantile machinery is kept because it is what a
recovered per-item spread would flow into, not because it moves money today.

The policy ceiling comes last. The expert pays `t = min(value, ceiling)`, so the assessment
reports, beside the value, which ceiling the policy applies to the line (`cap_kind`: a per-item
sub-limit, an agreed value that replaces it, the sum insured, another stated ceiling, or none)
and its amount when the documents put a number on it. A stated amount is a known `t` like a
stated value: the charge is `min(median, cap)` and `b` at most the cap plus the 1% margin,
reapplied after every optional post-processor. An unknown amount never lowers the charge: the
value is the right bet (game 10 paid it in full), and a charge above an unknown sub-limit is
still paid by the share of the field `r(a)` measures.

A ceiling whose amount is a placeholder changes neither the charge nor the limit, whatever its
kind. The sub-limit amounts live in the hidden schedule and differ per case: the watch template
with no schedule mentioned settled at `t` in [3,000, 3,022) in game 27 and at the full value in
games 10 and 44 (`t >= 7,225` and `t >= 9,361`), so no prior on the amount is defensible, and
across the three 71% of the field's charges between the sub-limit and the value were fair (15 of
21), above the 2/3 the reject rule needs. A 3,000 limit on those lines would keep 24.3k in game
27 and cost 17.9k and 21.7k of penalties in games 10 and 44. An agreed value or valuables
schedule replaces the sub-limit (game 41); `cap_kind` is logged either way, so the first visible
schedule amount can be read against it. `b` remains a threshold for each incoming charge, not
an aggregate spend cap.

Backtest over games 1 to 8, leave-one-game-out, our `b` settled against every charge the
field actually sent us: 25693 EUR of review losses against 28243 for the shipped conjugate
rule and 30696 for rejecting everything. The old rule was **worse than blanket rejection**.

Expected insurer cost per fair opponent, relative to `t`, on synthetic opponents drawn around
`t` (Monte Carlo, `s = 0.2`). This is the table that once justified the conjugate rule:

| opponents    | `b` = prior 1/3 q. | `b` = median | `b` = Bayes | `b` = prior 2/3 q. |
| ------------ | ------------------ | ------------ | ----------- | ------------------ |
| (-0.1, 0.1)  | 0.961              | 0.925        | **0.892**   | 0.902              |
| (-0.05, 0.2) | **0.669**          | 0.676        | **0.669**   | 0.703              |

Against a field that really is centred on `t`, the Bayes rule is never worse than the prior
quantile and saves 7%. That premise is exactly what the real field violated, so the 7% never
materialised and the rule is gone; nothing we learn from the logs now changes `b` except the
measured spread, and the cap above keeps even that from binding.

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
  The 1.61 was measured over the first 27 games; over the 87 now on record the same geometric
  mean is **1.376** across 432 doubly bounded items, and 246 of 1,010 items rely on the
  imputation. Moving the constant moves the shipped policy's settled net from 640,989 to
  574,782, so the absolute figures below carry that much model in them. It is a level effect
  that applies to every candidate alike, which is why the constant has not been retuned
  mid-tournament; it does flatter charge-raising candidates, so a close sweep should be rerun
  at both values.

A third rule is a habit rather than code: when a sweep says a constant should move, check how
many items carry the effect. Raising the charge coverage gate to 0.7 measured +5385 and was
picked by 26 of 27 leave-one-out folds, but only 10 items sit in that band and two of them,
straddling a bracket boundary, are the whole gain. Folds are not independent when a handful of
items drive the result.

Over the **87 reviewed games, 1,010 items**: what we submitted nets +404,327, the shipped policy
walked forward nets +640,989, and an oracle that charges and accepts exactly `t` nets
+2,467,920. We capture about a quarter of what a perfect estimator would. The gap to the oracle
is estimator accuracy; no pricing rule closes it. (The same three numbers over the first 27
games were -61,812, +33,324 and +764,543, which is the figure earlier reports quote.)

## 5. What the synthetic simulator concluded (tool removed)

Before enough real games existed, `c2f/simulate.py` ran a round-robin tournament of the model
against naive heuristics and against variants of itself on synthetic claims. It has been
removed: section 4's settlement against the real field supersedes it on every question it was
built to answer, and its synthetic opponents were never the field we actually play. Its
conclusions still stand behind the current design and are kept here:

- Profitability needs `s <= 0.2`. At `s = 0.3` the model loses money against a competent
  field even with perfect coverage. The estimator, not the pricing rule, decides whether we
  are profitable, which is why the assessment carries four voices and the pricing rule is a
  closed form.
- Overconfidence costs more than over-caution: claiming `s = 0.10` at a true 0.20 cost 40% of
  net, claiming 0.30 cost 22% (decision 6). Hence the sigma floor in `c2f/calibrate.py` and
  `SIGMA_MIN` in `c2f/assess.py`. `SIGMA_INFLATION` was set to 1.5 on that evidence and has
  since been measured back to 1.0 against real games.
- Coverage errors cost far less when the probability is calibrated: 5% to 10% wrong coverage
  calls cost 22% and 36%, against near-total loss when a team is confidently wrong. Both
  coverage cutoffs read `p_covered`, so an honest 0.6 is worth much more than a wrong 1.0.
- A wrong opponent model cost about 1%. That is why the fitted `Opponents` model and the
  Monte Carlo pricer that consumed it were never promoted, and are now removed
  (decision 56); `c2f/accept.py` fits the one field quantity that does pay, the share of
  reviewers that pays a charge above `t`.

## 6. Learning from rounds

Per round and item we expect to see at least our own settlement (paid or rejected, penalty
or not), possibly `t`, possibly opponents' `a` and `b` (leaderboard tabs "Transactions",
"Matchup"). In order of value:

1. Realized `t`: calibrate our estimator. Residuals `r = log t - log median_est`, bracketed
   rather than observed, so the midpoint of `[log(t_lo/m), log(t_hi/m)]` stands in. The level
   correction this once carried, `mu += mean(r)` per trade, is **gone**: once the per-line
   verdict retrieval removed the bucket biases it was correcting, every fitted shift lost money
   (decision 60). What is left is the RMS of `r`, isolated by assessment version, and even that
   is capped before it reaches `b` (section 3). Realized `t` now feeds the estimator through the
   prompt, as retrieved verdicts, not through a correction term.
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
0), so the charge is the median itself rather than 0 (decision 61), and 175 EUR flat only when
there is no median to scale. The one line that stays at 0 is a covered item the voices priced
at 0, where there is nothing to bet on.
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
