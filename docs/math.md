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
belief about `t`. Nothing couples line items unless a policy caps a total.

## 1. Coverage: `t = 0`

Uncovered items have `t = 0`: every `a > 0` is fraud and every `b > 0` pays for nothing, while
a covered item with `b = 0` costs `1.5a` against every opponent. A coverage error is worth
roughly the whole item value, a price error a fraction of it, so coverage is a separate
classification with its own confidence `p_covered` (section 5).

## 2. Issuer: choose `a`

**The median is not the median of the four voices.** Three of them are Gemini calls on one
prompt and one price table, so a median of four discards the blind fourth voice exactly when
the voices disagree. `c2f/assess.point_estimate` escalates onto the geometric mean of the two
highest when `max / min >= 1.4` on a line worth 600 EUR or more, or `>= 2.0` below that, and
trims an agreeing cheap line by 0.85, following the measured shrinkage: `a / t_mid` runs 1.70
below 60 EUR and 0.52 above 600. Decision 62.

**Shipped level, measured not derived.** `a = 1.00 * calibrated median`, above the coverage gate
and below it alike: the argmax of settled net money over the reviewed games (`c2f.backtest`,
decisions 41, 42 and 61). The derivation below is what it replaced. That derivation is correct
and needs a per-item spread we do not have: at our actual spread of 0.73 the revenue curve is
flat across a wide band and the LLM's own sigma carries no signal, so a per-item grid was
fitting noise around a constant.

Expected income per opponent with limit `b_j`:

```
E[income](a) = a * P(t >= a) + E[min(a, c) * 1{a > t} * 1{a <= b_j}]
```

Against careful opponents the second term vanishes and the problem is monopoly pricing against
an unknown willingness to pay `t`: maximize `R(a) = a * S(a)`, `S = 1 - F`. First-order
condition `a f(a) = S(a)` (unit elasticity, Myerson's virtual value `a - S/f = 0`). The
lognormal has an increasing *generalized* failure rate `a f(a) / S(a)`, so the revenue curve is
unimodal; its plain hazard rate eventually falls, which is why the argmax turns back up at
`s = 0.5`. Numbers for median 1:

| `s`  | `a*/median` | `P(a* > t)` | `E[income]/median` |
| ---- | ----------- | ----------- | ------------------ |
| 0.02 | 0.95        | 0.01        | 0.95               |
| 0.10 | 0.84        | 0.05        | 0.81               |
| 0.20 | 0.78        | 0.10        | 0.70               |
| 0.30 | 0.75        | 0.17        | 0.62               |
| 0.50 | 0.77        | 0.30        | 0.54               |

With +-20% uncertainty we earn 70% of `t`, with +-5% 88%. **Estimation accuracy is the whole
issuer game**; the pricing rule is a one-liner. Two thresholds from the synthetic tournament
that preceded the real games still hold: the model is profitable at `s = 0.2` and not at
`s = 0.3`, and overconfidence costs far more than over-caution (claiming 0.10 at a true 0.20
cost 40%, claiming 0.30 cost 22%, decision 6). Hence the sigma floor in `c2f/calibrate.py`.

Two facts the derivation does not contain, and which move the answer from 0.78 to 1.00:

- **Charging is free upside below the gate.** An uncovered item has `t = 0`, so any charge is
  fraud, and rejected fraud costs the issuer nothing. Charging 0 there is the most expensive
  habit available: +36,878 of income over the 100 reviewed items below the gate, simply from
  scaling the charge with the item instead of sending a flat 175 EUR.
- **A charge above `t` is not lost.** `c2f/accept.py` fits what share of the field pays a
  charge `a` above `t`, against the item's plausible value `m`:

  ```
  r(a) = q * Phi((bias - log(a / m)) / sd)      q = 0.40, bias = +0.28, sd = 0.87
  ```

  25% pay at the price level, 18% at 1.5x, 4% at 4x, over 87 reviewed games. It was q = 0.32
  over the first six and 0.42 over the first 27; the field loosened early and has since held.

`r(a)` settles fraud income in `c2f/backtest.py`, which used to score every charge above `t` as
worthless, and it is why an item we believe is uncovered is charged at all. It does not set the
charge: feeding it into a per-item optimiser pushed fair items over `t` and on game 8 turned 11
fraud charges into 19, costing about 5,700 net (decision 24). The shipped rule charges the
median and never more, so that cannot recur.

## 3. Insurer: choose `b`

For an incoming charge `a`: accepting costs `a`, rejecting costs `1.5a * P(t >= a | a)`.

```
reject  iff  P(t >= a | a) < 2/3
```

A common mistake, also produced by an LLM during research, is the newsvendor fractile
`1/(1+1.5) = 0.4`. That treats the reject cost as `1.5a` instead of the incremental `0.5a`.
The correct fractile is `0.5/(0.5+1) = 1/3`.

**The opponent's `a` is deliberately not used as a signal about `t`.** The conjugate closed
form is tempting (`log a = log t + N(cb, cs^2)` gives `log b = mu - (z sd + w cb) / (1 - w)`)
and it blew up on real games. The field is not one Gaussian around `t` but a mixture of teams
charging well under it and well over it, so `cb` fitted to -0.86 and the rule read every
incoming charge as evidence for a 2.4x larger `t`. The `1 / (1 - w)` amplification then lifted
`b` above our own median, and more uncertainty *raised* `b` instead of lowering it. Removed in
decision 27. Leave-one-game-out over games 1 to 8: 25,693 EUR of review losses for the quantile
rule below, 28,243 for the conjugate rule, 30,696 for rejecting everything. It was worse than
blanket rejection.

What is left is the honest quantile of our own belief, with the coverage mixture:

```
P(t >= b) = p_covered * P(t >= b | covered) >= 2/3
log b = log median - spread * Phi^-1( (2/3) / p_covered )
```

`spread` is not the sigma the assessment reports. It is the measured log error of our medians
(`c2f/calibrate.py`): **0.76** over games 1 to 8, **0.73** over all 87, against a reported sigma
of 0.4 to 0.5. The posterior is overconfident by more than half.

| `p_covered` | `spread` | `b / median` |
| ----------- | -------- | ------------ |
| 1.0         | 0.2      | 0.92         |
| 1.0         | 0.5      | 0.81         |
| 1.0         | 0.76     | 0.72         |
| 0.9         | 0.76     | 0.62         |
| 0.8         | 0.76     | 0.48         |
| <= 2/3      | any      | 0            |

**Two clamps collapse that table, and in production no row of it survives.** The spread is
capped at 0.22, because at the honest 0.73 the limit sits at 0.72 of the median and collects
1.5x penalties from half the field; that leaves 0.91. Then `b` is floored at our own charge,
which above the gate is the median itself, lifting 0.91 to 1.00. What ships is `b = 0` when the
median is 0 or `p_covered <= 2/3`, the stated value plus 1% when one is stated, and otherwise
`b = a`, bounded by a stated ceiling. Rejecting a charge we would have sent ourselves was never
defensible, and the floor is worth 1,458 EUR. The quantile survives only where a ceiling held
the charge down, and in `c2f/scoreboard.py`, which sweeps the thresholds. Read honestly, the
insurer rule is now "accept up to our own price".

**The policy ceiling comes last.** The expert pays `t = min(value, ceiling)`, so the assessment
reports which ceiling applies (`cap_kind`) and its amount when the documents state one. A
stated amount is a known `t`: charge `min(median, cap)`, limit the cap plus the 1% margin. An
unknown amount changes neither, because sub-limit amounts live in a hidden schedule and differ
per case: one watch template settled in [3,000, 3,022) in game 27 and above 7,225 and 9,361 in
games 10 and 44, so a flat 3,000 limit keeps 24.3k in the first and costs 17.9k and 21.7k in
the others (decision 58).

`b` is a threshold per incoming charge, not a spend cap: one line can accept 16 separate fraud
charges, each below `b` and each paid in full. Nothing bounds what one item costs us; only `b`
being right does.

## 4. Settling a candidate against the real field

`c2f/backtest.py` is the authority for every pricing constant. For each reviewed item the
leaderboard brackets the truth, `t_lo <= t < t_hi`, so a candidate `a` and `b` can be settled
against the charges the field actually sent and received:

```
income   n * a * [ P(a <= t) + (1 - P(a <= t)) * r(a) ]
cost     per incoming charge x: x when x <= b, 1.5x when x > b and x was fair, else 0
```

`P(a <= t)` is 1 below `t_lo`, 0 above `t_hi`, log-linear between. Calibration and field model
are refitted excluding the scored game, so a round is always priced by evidence from the
others. Three rules keep the harness from flattering itself, the first two added after it lied:

- **Bounds come from the other teams only.** Including our own charge in `t_lo` lets a policy
  raise the yardstick it is measured against.
- **An item nobody ever charged above is closed at `t_hi = 1.61 * t_lo`**, the geometric mean
  ratio where both bounds are known. Left open and credited half the income at any charge,
  every parameter that raised the charge scored better, which is what a broken objective looks
  like. The 1.61 was measured over the first 27 games; over 87 it is 1.376, and 246 of 1,010
  items rely on it, so the policy settles at 640,989 against 574,782 at the tighter value. A
  level effect on every candidate alike, but it flatters ones that raise the charge.
- **Check how many items carry the effect.** A habit rather than code. Raising the coverage
  gate to 0.7 measured +5,385 and won 26 of 27 leave-one-out folds, but only 10 items sit in
  that band and two of them, straddling a bracket boundary, are the whole gain. Folds are not
  independent when a handful of items drive the result.

Over the **87 reviewed games, 1,010 items**: what we submitted nets +404,327, the shipped
policy walked forward nets +640,989, an oracle that knows `t` nets +2,467,920, so we capture
about a quarter of a perfect estimator. The gap to the oracle is estimator accuracy; no pricing
rule closes it. That is also the order of value in what each round teaches. Realized `t`
calibrates the estimator, though not as a level correction: every fitted shift lost money once
retrieval removed the bias it corrected (decision 60), so realized `t` now reaches the estimator
through the prompt. The field's willingness to pay above `t` is the one opponent quantity worth
modelling. Our own settlements alone are coarse, but enough to check that `P(a > t)` sits near
the 5 to 10% section 2 implies.

## 5. Coverage uncertainty

With `P(covered) = p`, the belief is `p * lognormal + (1 - p) * delta_0`.

- **Issuer:** `E[income] = p * a * S(a)`, so the argmax is unchanged and `a` does not depend on
  `p` above the gate. Below it only `a * r(a)` is left, which is positive, so an uncovered item
  is charged rather than skipped, falling back to a flat 175 EUR when it has no value at all.
- **Insurer:** `P(t >= a | a)` is multiplied by roughly `p`, so reject when
  `p * P_cov(t >= a | a) < 2/3`. With `p < 2/3`, `b = 0` outright.

That is the asymmetry: doubt about coverage makes us a strict insurer and a normal issuer.

## 6. What does not matter

- The cap `c >= 4t` only binds on fraud at more than 4x the fair value.
- Correlated errors across items change the variance of our net, not its expectation. Scoring
  is total money, so we are risk neutral.
- Equilibrium computation. The field is heterogeneous and learnable; best-respond to it.
- An LP. Nothing couples the items unless a policy caps the total payout.
