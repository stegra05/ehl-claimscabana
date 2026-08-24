# Experiments and results

Every experiment that is documented somewhere in this repo, with its harness, its evidence
base, its number and what was done about it. Where two sources disagree, the run records win
and both numbers are shown.

Sources are `docs/decisions.md`, `docs/evaluation.md` and
`docs/reports/g028-core-model-and-strategy.md`, plus `docs/bench.md`, `docs/predictions.md` and
`docs/strategy-backtest.md`, which PR #34 deleted along with the tooling they described. For
those three this file is now the surviving record, so the harnesses named below
(`bench.py`, `variants.py`, `policy_lab.py`, `risk.py`, `monte_carlo.py`, `hmm.py`, `fit.py`,
`simulate.py`, `strategy_backtest.py`, `evaluate.py`) no longer exist in the tree. The results
are kept because they are why the surviving policy looks the way it does.

## How to read the evidence column

| Tier | Meaning |
| --- | --- |
| **live** | Happened in a scored game. Strongest, but confounded: several changes usually shipped together. |
| **walk-forward** | Replay where game `g` was fitted only on games before `g`. The honest offline tier. |
| **held-out** | Constants frozen on an early block, scored on a later block. |
| **in-sample** | Fitted and scored on the same games. Directional only. |
| **synthetic** | Simulator or generated cases. Says what a mechanism does, not what it earns. |

Two standing caveats that apply to every euro figure below. `backtest.py` measures *relative*
policy differences, not money: its replay of what we submitted reads -61,812 EUR where the
leaderboard read +6,267 EUR, because it only credits income where the field proved a bracket.
And counterfactual issuer income is not identifiable from the logs at all, so anything that
depends on the field paying a charge above `t` runs through the fitted `accept.py` model.

---

## 1. Assessment: which prompt, how many voices

Harness: `c2f/bench.py` with `c2f/variants.py`, settled against the real field on reviewed
games. Net EUR per game unless stated.

### 1.1 First sweep, games 1, 2 and 4 (12 variants, 3 to 15 reps each)

| Experiment | Result vs `base` | Decision | Source |
| --- | --- | --- | --- |
| `retr` retrieval of earlier verdicts in the prompt | **+25% net**, bias -0.29 vs -0.41 | **Adopted.** The only method whose value grows with every game. | bench.md |
| Per-line verdict retrieval, invoice last (59) | median &#124;log&#124; error 0.236 to **0.146**, bias to 0, crossings 67 to 40, net 305,128 to **446,206** | **Shipped** | `bench.py`, 33 games |
| Escalate onto the two highest voices on disagreement (62) | **+92,576** over games 54 to 82, +88,181 with fraud zeroed. One line is 56% of it | **Shipped** | `price_sweep.py` |
| `noimg` drop the photo from the assessment call | **+22% net**, same coverage | **Adopted.** Photos are AI-generated scenes with no item-level evidence, and their presence lowers Flash's prices. | bench.md |
| `ens3` three identical calls aggregated | **+20% net**, run-to-run sd halved (1355 vs 2743) | **Adopted for stability, not accuracy.** All 15 base and all 15 ens3 runs miss the same items. | bench.md |
| `det` deterministic keyword caps | **+10 EUR** over 45 cached runs | **Kept as a free safety net.** Expect nothing from it. | bench.md |
| `imgcall` separate vision call feeding text | level with base, +2 s | Rejected as a default. | bench.md |
| `invtext` raw invoice text for per-invoice rules | no gain | Rejected. | bench.md |
| `adv` adversarial fraud checker | **-14% net** | Rejected. It zeroes items the expert paid. | bench.md |
| `rules` condensed policy rule sheet | **-16% net**, worst coverage 29/34, +5 s | Rejected. Policy length is not the bottleneck. | bench.md |
| `decomp` hours x rate + material decomposition | -16% net | Rejected. Prices do not move up and more charges cross `t`. | bench.md |
| `gpro` gemini-3.1-pro, thinking high | no gain, 38 s | Rejected. | bench.md |
| `luna` gpt-5.6-luna as the single call | game 1 +50%, game 2 **-3,422** | Rejected as the single call: prices services right, goods 2x the expert. | bench.md |
| `combo` retr + ens3 + caps | 85/85 coverage, tightest spread | Shipped as `prod`. | bench.md |

### 1.2 Voices and the price table, games 1 to 17, one rep each

Sum of net over 17 games. `calibrated` applies the trade x unit shift fitted leave-one-out on
the variant's own runs.

| Variant | Raw net | Calibrated net | Sec median / max |
| --- | ---: | ---: | ---: |
| `g3` three Gemini, full table (live to game 17) | 131,914 | 138,626 | 6.8 / 11.7 |
| `g3_luna` full table + Luna | 143,029 | 129,943 | 8.0 / 12.0 |
| `g3r` three Gemini, ranges only | 154,112 | 144,900 | 6.4 / 15.0 |
| **`g3r_luna` ranges + Luna** | **162,540** | **163,587** | 7.6 / 13.1 |
| `g3nt` three Gemini, no table | 110,783 | 148,244 | 4.8 / 12.5 |
| `g3nt_luna` no table + Luna | 123,912 | 147,751 | 8.4 / 15.0 |

`g3r_luna` is the only variant best in both columns and has been the live assessment from
game 20 on. Per game the table decides games 10 and 12 (valuables, +20k to +35k with it) and
game 17 (m2 rates, -29k with the full table, -22k with ranges, -10k without).

### 1.3 The anchoring finding

| Observation | Number | Source |
| --- | --- | --- |
| Three Gemini calls with the full median column agreed within 5% on 41 of 118 items | On those, median log error **0.43** and 51% off by more than 0.4. When they disagreed: **0.29** and 39%. | evaluation.md |
| Concrete failure | Game 17 item 8, 82.8 m2 x 9 EUR = 745 three times, `t >= 1690`. | evaluation.md |

Agreement was evidence of a shared anchor, not of accuracy. This is what motivated the range
table and the blind fourth voice.

### 1.4 Price table recalibration after game 17

Every covered historical item was matched by hand to its row and compared against the observed
per-unit `t` bounds. Hourly rates, Spachteln, Trockenbau, Spuelkasten, Klimageraet,
Raumtrocknung, Luefter and Seitenkanal were right within 20%. Corrected rows:

| Row | Was | Observed `t` per unit | Now |
| --- | ---: | --- | ---: |
| Altbelag entfernen (m2) | 9 | 29-34, 32-37, >= 20 | 28 |
| Sockelleiste demontieren (lfm) | 5 | 9.4-10.8 | 10 |
| Anfahrtspauschale | 35 | 63-90 | 75 |
| Leckortung Pauschale | 300 | 402-460 on five cases | 430 |
| Feuchtigkeitsmessung | 140 | 150-230 | 200 |
| Bautrockner Miete | 40 | 49-100 | 65 |
| Diagnose Ueberspannung | 85 | 114-133 | 120 |

---

### 1.5 Household contents, and the noise floor of a one-run A/B (games 55 to 75)

Games 55 to 75 under-price theft and contents lines badly: category median `m / t_lo` is **0.22**
against 1.00 before game 54, worth 95,896 EUR of forgone income (docs/post-54-review.md). The five
worst lines all carry `quantity = 1, pcs` while the description names a group, so the hypothesis was
a scope error: the voices price one coat where the invoice claims a wardrobe. Two prompt edits were
built as `c2f/bench.py` variants and run on all 21 games of the current prompt's era:

- `bundle`: a line naming a category or group of contents claims the whole group, and a quantity of
  1 on such a line means one claim, not one object.
- `upgrade`: drop the "price upgrades at the cheapest standard-grade equivalent" clause.

| variant | med &#124;log&#124; | bias | big &#124;log&#124; | crossings | net | vs `now` |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `now` (shipped prompt) | 0.175 | -0.084 | 0.529 | 20 | 170,369 | |
| `now2` (shipped prompt again) | 0.196 | -0.068 | 0.520 | 22 | 162,938 | -7,431 |
| `bundle` | 0.162 | -0.045 | 0.428 | 22 | 213,868 | +43,499 |
| `bundle2` | 0.196 | -0.042 | 0.489 | 25 | 178,943 | +8,574 |
| `upgrade` | 0.196 | -0.017 | 0.343 | 24 | 178,258 | +7,889 |
| `both` | 0.191 | -0.017 | 0.335 | 23 | 211,986 | +41,618 |

**Not shipped, and the reason is the method.** The same prompt sampled twice moves the settled net
by 7,431 and the same variant twice by 34,925, so a one-run A/B over 21 games cannot resolve
anything below about 35,000 EUR. `bundle`'s +43,499 was 94% three items and its largest, g62p1 at
+30,136, is a boiler line the clause never touches. Run each arm at least twice before believing a
money number from this harness.

**And the clause does not do what it was written for.** On the five contents lines it targets:
g68p1 275 to 275 (`t_lo` 1,555), g68p2 110 to 110 (499), g68p3 182 to 110 (855, worse), g68p4 120 to
190 (2,234), g66p1 497 to 899 (2,207). The voices are not misreading the scope of those lines. They
price household contents an order of magnitude below what this expert pays, and being told the line
is a bundle does not get them there. What did move, consistently across both runs, is the overall
bias: -0.076 mean against -0.044, and `big |log|` 0.525 against 0.459. That is a real but small
effect spread over many lines, not the contents fix.

Next test for this category is an anchor rather than an instruction: the expert's own settled
amounts on contents claims, the way `c2f/recall.py` supplies them per line, for the lines where no
earlier line matches.

## 2. Pricing constants

Harness: `c2f/backtest.py`, settling a candidate `a`/`b` against the charges the field actually
sent and received. Baseline over 27 games: the pre-work policy nets -8,507 EUR and what we
actually submitted nets -61,812 EUR.

| Experiment | Result | Decision | Evidence |
| --- | --- | --- | --- |
| Charge below the gate: `0.75 * median` instead of flat 175 | **+36,878 income** over 100 items below the gate, better on 76, worse on 21 | Shipped (41), haircut later dropped | walk-forward + LOO |
| Charge below the gate: drop the haircut, `1.00 * median` | **+22,215**, positive in every window; interior optimum (0.5x -39,164, 0.9x -2,542, 1.25x -26,129); 92 items up against 6 | **Shipped** (61). Rejected fraud is free, so the haircut only deepens a wrong coverage call | walk-forward |
| Charge above the gate: `1.00 * median` instead of the Myerson grid | **+8,448 net** over 27 games, better in 15, worse in 8, median +899 per game, trimmed mean +833; LOO picks 1.00 in 22 of 27 folds | **Shipped** (decision 42) | walk-forward + LOO |
| Retune the covered multiple to 1.05 through game 31 | +2,699 EUR overall but **-2,666 on the late block**; the optimum had already moved from 0.95 after one game | **Rejected.** A 5,000 EUR materiality rule now guards this constant (decision 55) | held-out |
| Raise the coverage gate 0.5 to 0.7 | +5,385 EUR, LOO picks 0.7 in 26 of 27 folds, but **only 10 items** sit in the band and two of them drive the whole gain | **Rejected** (decision 47) | LOO, judged not independent |
| Floor bid 250 instead of 175 | Game 11's 22 items: **27,234 against 21,536**, plateau from 250 to 500 | **Shipped at the low end of the plateau** (decision 43) | one live game |
| Floor bid limit: `b = 0` vs accept-all with no belief | **633,025 against 902,508** EUR of cost | `b = 0` on the provisional bid | in-sample |
| Uninsured-whole-case branch | **+139 EUR**, neutral | Kept | in-sample |
| `b >= a` clamp | **+1,458 EUR** at the new charge, 0 at the old one | Kept, and criticised as issuer/reviewer coupling | in-sample |
| Game-8 fitted field mixture scaling charges | Offline **+35%** on raw estimates. Counterfactual on game 8's own truth: **flat 130 nets 17,814, the mixture 7,754**; 19 of 39 charges crossed `t` instead of 11. Live cost about **-5,700 EUR** | **Rolled back the same hour** (decisions 24, 25) | live |
| Per-trade and trade x unit calibration vs one global shift | On 15 games the global shift won out of sample (LOO rms 0.731 vs 0.749). On 27 games the split wins by **8,926 net** | Split kept (44), then all shifts removed | LOO |
| Any median shift, replayed on the retrieval prompt over 35 games | none **440,393**, old shifts 314,445, re-fitted 310,994 to 314,958 | **All removed** (60): retrieval removed the biases they corrected | walk-forward |
| Coverage recalibration onto the observed rate | `p_covered = 0` is right 90% of the time, `= 1` is right 92%, but remapping changes net by **-0.5%** | **Rejected** (decision 26) | in-sample |
| Switch the fraud channel off above `p_covered` 0.6 / 0.9 / 0.99 | **-4%** (48,987 vs 51,061) | Rejected | in-sample |
| Field model: fitted `q, bias, sd` vs a constant acceptance rate | Constant fits **48 log-likelihood units worse** and would reward arbitrarily large charges | Fitted model kept (decision 24) | MLE over 199 fraud charges |

### 2.1 How real the pricing gain is

The headline "+41,831 over 27 games" is in-sample and roughly twice the honest number.

| Check | Result |
| --- | --- |
| Sensitivity to the fraud channel: set `q = 0`, nobody ever pays fraud | Still **+16,169** ahead of the old rule. The change is not a bet on sloppy reviewers. |
| Blocked split: constants chosen on games 1 to 17, frozen, scored on 18 to 27 | **-34,907 against -31,258** for the shipped Myerson rule. On a genuinely held-out block, a frozen constant loses. |
| Expanding window, which is what production does | **-63,815 against -84,137**, i.e. **+20,322 over 19 games**, better in 12 and worse in 5. This is the number to plan with. |
| Worst single game | **-22,014** (game 24), where an item with median 1,100 had a bracket of 240 to 1,384. |
| Whole pricing programme against an oracle that knows `t` | **33,324 against 764,543** then; over 97 games **817,365 against 2,739,372**. The estimator is still the whole game. |

---

## 3. The acceptance limit

| Experiment | Result | Decision | Evidence |
| --- | --- | --- | --- |
| Original conjugate limit from the fitted opponent charge | Review losses games 1 to 8 were **28,243 EUR against 30,696** for blanket `b = 0`. The fit skipped `amount <= 0`, i.e. every rejected fraud charge, giving `charge_bias = -0.86` where the uncensored mean over 322 incoming charges is **+0.07** | **Deleted** (decision 27) | live + refit |
| Replacement quantile rule `log b = log m - spread * z((2/3)/p)` | Leave-one-game-out **25,693 EUR** of losses: 2,550 better than submitted, 5,003 better than rejecting everything | **Shipped** | LOO |
| Flat multiples of the median | `b = 0.65 * median` costs **+6,619**; `b = 1.00 * median` gains 1,458, inside the noise of a curve spanning 3% of total cost | Rule left alone (decision 45) | in-sample |
| Replay of every incoming charge over 17 games at `b = k * median` | k = 0.91 (live) loses 98k, k = 1.5 loses 111k, k = 2 loses 122k, accept-all loses 150k. Penalties fall and wrong accepts rise one for one | The limit is not the lever, the median is | in-sample |
| Valuables `b = 4 * median` | **+25,654 EUR** as first measured; re-measured over games 7 to 42 it is **-13.1k**, all wrong accepts on lines that were not valuables | Shipped (38, 46), **removed** (58) | in-sample |
| The same rule, live | Game 27: one false coverage call set `b = 65,051.60` and cost **48,274.57 EUR** of wrong accepts, the batch's largest regression | Flagged for removal in the core report | live |
| Cap unstated limits at 3,000 EUR | **+48,274.57 EUR** through game 31, entirely game 27; over games 7 to 42 net **-2.5k**, a coin flip between two kinds of one case | Circuit breaker (54), **removed** (58) | retrospective |
| Both limit hacks replaced by one per-item policy ceiling | Only a stated cap amount binds `a` and `b`. Over 46 games the policy moves **223,110 to 291,069** | **Shipped** (58) | walk-forward |
| A 3,000 EUR prior for an *unstated* sub-limit | Keeps 24.3k in game 27, costs 17.9k and 21.7k in games 10 and 44 on the same template | Rejected: the amounts are hidden and differ per case | walk-forward |
| The same cap chosen honestly: games 1 to 20 select 2,500 EUR | **+45,396.88 EUR** on games 21 to 31 | The only genuinely held-out version of this result | held-out |
| Reject-all as a production policy, games 20 to 28 | Looks **29,936.91 EUR better**, but only because it avoids game 27. Excluding game 27 it is **14,521.54 EUR worse** | Rejected. The target is extreme limits, not all positive limits | live replay |

---

## 4. Research policies, none promoted

| Policy | Harness | Result | Status |
| --- | --- | --- | --- |
| Quasi-Monte Carlo pricing (`monte_carlo.decide`) | paired simulator, 8 seeds x 80 rounds | Ties the analytic rule when coverage is certain; **+0.1 / +0.9 / +2.4** per matchup-item at 5 / 10 / 20% coverage error | Our coverage sits at the 5% row, and the gain rests entirely on `coverage_error`, which nothing fits |
| The same, on three games with complete estimate logs | conservative replay, 37 items | **+2,297, -26, +13,869** | Below the four-game gate |
| Robust CVaR Monte Carlo (`decide_robust`) | paired synthetic | **-26 per matchup-item** | Gate correctly refuses |
| Two-state HMM opponent regime | synthetic state switch | At a true bias of 0.25, pooled predicts -0.025 and the HMM ~0.20 | Opt-in, guarded: without the guard, seven quiet games plus one spike forecast 2.55 |
| Family-weighted value scenarios | expanding walk-forward, 91 items | **-16,358 to -26,048** | Not activated |
| Interval-censored calibration | expanding + fixed holdout | **-14,637 to -42,872** expanding, **-15,690 to -16,569** held out | Not activated |
| Factorized coverage probability | not backtestable | Historical voices recorded only `p_covered` | Cannot be evaluated without rerunning old cases |
| Adaptive-review plugin | `policy_lab.py`, games 1 to 19 | One active activation **+1,038**; with the 3% scout, five activations **+1,245**, no negative game | Opt-in via `C2F_PLUGINS`. Enabled in game 28 and deliberately made no change |

---

## 5. Simulator and synthetic accuracy

| Experiment | Result | Source |
| --- | --- | --- |
| Overconfident sigma: claim 0.10 when the truth is 0.20 | **-40% net** | decision 6 |
| Overcautious sigma: claim 0.30 when the truth is 0.20 | **-22% net** | decision 6 |
| Fair vs aggressive pricing against an early field | **+130 fair against +9 aggressive** per round | decision 7 |
| A wrong tight opponent model | **-15%** | decision 8 |
| Simulator harness bug: shared RNG in field order | A team's slot was worth several net points on its own. The earlier "analytic 24.4, Monte Carlo 19.7" result was a slot artefact and is withdrawn | decision 29 |
| `evaluate.py` on generated cases | Coverage 27/27, stated values and caps 21/21, but all 21 true values inside the 80% interval, so the intervals were far too wide; the resulting `b` rejected fair charges at 0.9 `t` (net -974 against a fair opponent) | decision 17 |

The synthetic accuracy caveat is recorded in the module itself: the craftsman prices in the
eval come from our own table, so a price error of 0.00 says nothing about real market accuracy.

---

## 6. Live outcomes

Strategy epochs as actually observed in the run records, not as documented at the time.

| Epoch | Games | What actually ran |
| --- | --- | --- |
| S1 | 1 to 2 | One Gemini call, full table, photos; fitted opponent model drives both `a` and a conjugate `b`; uncovered charge 0 |
| S2 | 3 to 5 | S1 plus calibration from reviewed `t` bounds |
| S3 | 6 | Three parallel calls, retrieval, geometric aggregation, keyword caps, no photo |
| S4 | 7 | S3 plus flat 130 EUR on low-coverage items |
| S5 | 8 | Fitted field-acceptance mixture. Rolled back |
| S6 | 9 to 10 | Flat 130 restored, old conjugate `b` |
| S6-fail | 11 | No submission: position 12 absent from a legitimately gapped invoice |
| S7 | 12 | Opponent fit removed from live pricing, `b` becomes a quantile of measured median error |
| S8 | 13 to 16 | Spread capped near 0.22, `b >= a` enforced |
| S9 | 17 to 19 | Trade calibration, 145 EUR uncovered charge, provisional submission. **No Luna voice in any scored run** |
| S10 | 20 to 28 | Three Gemini range voices plus one blind Luna voice, log-median aggregation, trade x unit calibration, 175 EUR uncovered charge, whole-case market medians, 4x valuables limits |
| S11 | 29 to 49 | Charge 1.00 x median above the gate, 0.75 below; from 34 the 3,000 EUR cap beside the 4x valuables limit |
| S12 | 50 to 54 | One per-item policy ceiling replaces both limit hacks |
| S13 | 55 to 81 | Per-line verdict retrieval, invoice last, no median shifts. First epoch stamped `line-recall-v1` |
| S14 | 82 to 86 | Charge 1.00 x median below the gate too |
| S15 | 87 on | Escalation onto the two highest voices on disagreement |

Boundaries are merge times against the game clock.

Per-game net (EUR), from the reconstructed item-level economics:

| Game | Net | Game | Net | Game | Net | Game | Net |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | +13,441 | 8 | +8,651 | 15 | +6,660 | 22 | +12,475 |
| 2 | +10,355 | 9 | +19,495 | 16 | +390 | 23 | -1,584 |
| 3 | 0 | 10 | **-37,893** | 17 | **-44,462** | 24 | **+40,917** |
| 4 | +3,847 | 11 | **-36,017** | 18 | -18,435 | 25 | -11,050 |
| 5 | +997 | 12 | -13,096 | 19 | +21,639 | 26 | +2,563 |
| 6 | +7,241 | 13 | +6,206 | 20 | +1,493 | 27 | **-31,557** |
| 7 | +9,291 | 14 | +1,685 | 21 | +1,455 | 28 | +5,525 |

Cumulative net after game 28: **-19,765.73 EUR**, rank 6. Games 1 to 9 built +73,318 EUR;
games 10, 11, 17 and 27 removed 149,929 EUR between them.

The per-game table stops at game 28. The trajectory since, per report checkpoint:

| After game | 28 | 39 | 43 | 54 | 75 | 78 | 90 | 97 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| net | -19,766 | +2,496 | -71,051 | +48,966 | +146,696 | +196,025 | +619,424 | **+848,081** |
| rank | 6 | 4 | 6 | 4 | 3 | 3 | 1 | **1** |

Game 43 is the low point, and S13 is where the money was made: `g043` concluded that no flat
charge-level change wins, which sent the work into the estimator.

### The four expensive rounds, and what each proved

| Game | Loss | Root cause | Fix |
| --- | ---: | --- | --- |
| 10 | -37,893 | Valuation, not coverage. An "expensive watch" assessed at 1,392 against `t >= 7,225`; `b = 980` rejected 9 of 12 fair charges | Qualifier-driven valuables tiers in the prompt and the price table (decision 32) |
| 11 | -36,017 | Operational. A legitimately gapped invoice failed a strict `1..n` position check three times, then the window closed | Gaps allowed; provisional submission added (decisions 21, 43) |
| 17 | -44,462 | Under-estimates on the big craftsman lines with `b = 1.06a`, so 11 to 12 of 12 to 14 fair charges per line were rejected: 20.6k of penalties, plus 7.1k of wrong accepts on four over-estimates | Range table, blind fourth voice, trade x unit calibration (decisions 34 to 37) |
| 27 | -31,557 | One false-positive coverage call on an uncovered robbery compensation line, times the 4x valuables limit, gave `b = 65,051.60` and 48,274.57 EUR of wrong accepts | 3,000 EUR tail guard (decision 54), itself replaced by the per-item policy ceiling once it had cost 26.7k in game 41 (decision 58) |

Three of the four are the same shape: a single item where the estimator was badly wrong, times
a rule with no ceiling.

### What the run records contradicted

| Claim | Record |
| --- | --- |
| The Luna four-voice design ran from game 18 | It first affected **game 20**. Games 18 and 19 used the full-table three-Gemini assessment |
| The uncovered charge was 175 EUR from game 17 | Games 17 to 19 submitted **145 EUR** |
| Structured logging stalled at game 19 | `out/runs.jsonl` has 71 records through game 28. The apparent cutoff was reading the committed `data/` snapshot |
| Game 28's boiler charge was 2,000 EUR | The submission receipt says **7,313.49 EUR**; `review.py` had stored the capped payout as our charge. Fixed, and the capped amount is now a separate field |

---

## 7. Latency

| Measurement | Value | Source |
| --- | --- | --- |
| Typical end-to-end game | 4 to 10 s | run records |
| Slowest scored game | 25.90 s (game 8, S5) | run records |
| Assessment, three parallel Gemini calls alone | ~8 s | bench.md |
| Assessment with the Luna voice | 7.6 s median, 13.1 s max over 17 games | bench.md |
| Luna at reasoning high, full schema | 30.6 s | bench.md |
| Luna at reasoning none, lean schema | ~8 s | decision 34 |
| gemini-3.1-pro, thinking high | 38.5 s | bench.md |
| Voice deadline in `assess.py` | 15.0 s, then late voices are dropped | code |
| Budget available | 60 s hard window | AGENTS.md |

---

## 8. Open experiments

Documented as wanted but not yet run, or run and inconclusive:

- Isolating the S10 bundle. Range table, Luna voice, log-median aggregation, trade x unit
  calibration and the expanded price rows all shipped together in games 20 to 28. Their
  individual values are not identified.
- The 175 EUR uncovered charge and the whole-case market-median branch worked in game 28, but
  one all-fraud case does not identify the best charge level.
- `coverage_error` in `models.Opponents` is a prior, not an estimate. The Monte Carlo policy's
  entire advantage depends on it and it has never been fitted from the fraud verdicts.
- The bucket estimator in `state/eval/` has never fed a live decision, and its own module
  docstring says nothing should be trained on it until fair and fraud accepts can be told
  apart from our own team-scoped rows.
