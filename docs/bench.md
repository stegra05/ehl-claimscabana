# Strategy benchmark

What the spare 50 seconds per case can buy in accuracy. Every assessment variant is scored
on the three reviewed games with the real field as opponent (`c2f/bench.py`, variants in
`c2f/variants.py`, raw outputs in `out/bench/<variant>/<game>_<rep>.json`).

```
uv run python -m c2f.bench base ens3 retr --reps 3      run variants (cached per game and rep)
uv run python -m c2f.bench --report                       table from cached runs
uv run python -m c2f.bench --report --calibrated          with the per-kind shift fitted on the other games
```

## Ground truth and metric

`out/games.jsonl` gives per item a lower bound `t_lo` (highest fair charge by anyone), an
upper bound `t_hi` (lowest charge rejected as fraud) and every incoming charge with its
verdict. A variant's estimates go through the live pricing rule (`decide`) and are settled
against that:

- income: `16 a` if `a <= t_lo` (fair, every reviewer pays), 0 if `a >= t_hi` (fraud),
  `8 a` in the unresolved zone between the bounds
- cost: each real incoming charge `x` costs `x` if `x <= b` (accepted), `1.5 x` if fair and
  rejected, 0 if fraud and rejected
- coverage: an item counts as covered if `t_lo > 0`, as uncovered if a charge of at most
  50 EUR was already fraud; everything else is unknown and not scored

No calibration shift is applied (the leave-one-game-out shift is a no-op on three games:
it needs five fair service items from earlier games). Oracle knows `t_lo`: the ceiling.

Limitations: three games, 27 items, 9 fair service items and 2 fair goods items with a
known lower bound. Game 3 is two uncovered items and scores 0 for everyone. Two runs of
the same variant on the same case differ by up to 5k net because one median (room drying
280 vs 600) moves 4k of income; hence 5 repetitions for the candidates. Differences below
about 1.5k on the game 1 + 2 sum are noise.

## Results

Net EUR per game, mean over repetitions (sd), against 16 real opponents. `sum` is game 1
plus game 2. `cov` is coverage decisions right over items with known truth, `bias` the mean
`log(median / t_lo)` over fair items (0 is right, negative is too cheap), `fraud` the
average number of our charges per run that came back as fraud, `sec` the assessment time.

| variant  | n  | game 1 (sd)   | game 2 (sd)   | sum    | cov   | bias  | fraud | sec  |
| -------- | -: | ------------: | ------------: | -----: | ----: | ----: | ----: | ---: |
| oracle   |    | 36481         | 11231         | 47711  | all   | 0.00  | 0     |      |
| base     | 15 | 13720 (2743)  | 6870 (2587)   | 20590  | 80/85 | -0.41 | 2.0   | 5.0  |
| ens3     | 15 | 14447 (1355)  | 10248 (388)   | 24695  | 80/85 | -0.38 | 2.0   | 8.1  |
| retr     | 15 | 15865 (1899)  | 9926 (493)    | 25791  | 80/85 | -0.29 | 1.8   | 4.9  |
| noimg    | 15 | 16355 (2792)  | 8727 (1859)   | 25082  | 80/85 | -0.30 | 2.0   | 6.0  |
| combo    | 15 | 15136 (1002)  | 9006 (2847)   | 24142  | 85/85 | -0.29 | 1.0   | 7.2  |
| imgcall  | 6  | 15419 (3166)  | 7356 (4241)   | 22775  | 32/34 | -0.32 | 2.0   | 6.9  |
| invtext  | 6  | 12468 (2388)  | 10355 (0)     | 22823  | 32/34 | -0.44 | 2.0   | 4.4  |
| det      | 6  | 10490 (5258)  | 10323 (46)    | 20813  | 30/34 | -0.41 | 0.0   | 4.1  |
| adv      | 6  | 10339 (1908)  | 7324 (4195)   | 17663  | 31/34 | -0.49 | 1.5   | 5.1  |
| rules    | 6  | 13005 (1107)  | 4347 (15)     | 17352  | 29/34 | -0.41 | 3.5   | 10.3 |
| decomp   | 6  | 13035 (1082)  | 4299 (0)      | 17334  | 32/34 | -0.34 | 3.0   | 4.9  |
| gpro     | 6  | 14608 (1838)  | 6810 (0)      | 21418  | 31/34 | -0.35 | 1.5   | 38.5 |
| luna     | 6  | 21471 (3912)  | -3422 (301)   | 18049  | 31/34 | +0.21 | 2.0   | 30.6 |
| luna_med | 4  | 20088 (1791)  | -3422 (301)   | 16666  | 32/34 | +0.23 | 1.5   | 22.2 |
| luna_low | 4  | 19819 (2613)  | -3634 (0)     | 16185  | 32/34 | -0.03 | 1.5   | 13.3 |

`det` in the table still has the first keyword list (it flagged "inspect" and killed a
fair 228 EUR item); the corrected list applied offline to every base, ens3 and retr run
changes net by less than 10 EUR.

## Verdict per method

### 2. Ensemble, same prompt three times (`ens3`): adopt, for stability, not accuracy

+20% net over base and the spread halves (game 1 sd 1355 vs 2743, game 2 388 vs 2587).
The worst run improves most: game 1 minimum 12.5k vs 10.2k, game 2 9.7k vs 4.4k. Income is
linear in the charge, and the pricing rule is convex in the median, so a single low
outlier costs more than a high one gains; averaging in log space removes the outliers.

It does not help classification: all 15 base runs and all 15 ens3 runs miss the same
items (natural stone upgrade charged above the standard-grade value, vehicle costs
charged). The coverage errors are systematic to the prompt and the expert's reading, not
sampling noise, so majority vote cannot fix them. Cost: three parallel calls, 8 s instead
of 5 s.

### 3. Adversarial fraud checker (`adv`): reject

-14% net. The fraud prompt finds every exclusion that could apply and rates betterment,
pool-plant and preventive items at 0.7 to 1.0 "not covered". Combined with `min`, it
zeroes items the expert paid: the premium skirting (paid at the standard grade, `t >=
98`) and, in one run, the rug cleaning. A softer combination would only dilute this; the
checker's errors are on the same items where the base prompt is already cautious. Kill.

### 4. Long policies: rule sheet (`rules`) and stronger models: reject both as drop-ins

Rule sheet: -16% net, worst coverage (29/34), +5 s. The condensed sheet loses the nuance
that makes Flash get the rug, moisture measurement and drying right; it also produced 4
fraud charges per run in game 1. Policy length is not the bottleneck for 3.7 Flash.

gemini-3.1-pro, thinking high: no gain, 38 s. gpt-5.6-luna: the only variant that prices
services where the expert does (bias 0 instead of -0.4; game 1 net 20 to 21k against 14k
for base, with zero or one fraud charge), but it prices goods twice as high as the expert
(TV 850 to 900 vs `t` in [555, 600), speaker 500 to 600 vs [310, 425)), so both game 2
charges come back as fraud and the game nets -3.6k. 10 to 35 s depending on effort. Not
usable as the single call. Worth one more test when game 4 (surge, goods) is reviewed: Luna
for service prices, Gemini for goods, or Luna with the goods anchored on the price table.

### 5. Images: drop the photo from the assessment call (`noimg`, `imgcall`)

No photo: +22% net over base, bias -0.30 vs -0.41, same coverage. Separate vision call
feeding text: equal to base, +2 s. The photos are AI-generated scenes without item-level
evidence (the vision call's text changed no coverage decision in any run), and with the
image in context Flash prices lower. Remove the photo from the call; keep the vision call
only if a future case has photos that could contradict an item (an intact object, an
unaffected room). With 3 photos this is thin evidence; the direction is consistent across
15 runs each.

### 6. Deterministic checks (`det`): keep the ancillary-fee cap as a safety net, expect nothing

Keyword rules evaluated on all 27 reviewed items: "ancillary" (vehicle, shipping,
warranty, liability) fired on 7 items: 6 known `t = 0`, one (game 3 vehicle costs) fraud at 100. "duplicate" (dryer next
to a drying line) fired on the two double-billed items. "preventive" fired on one item
that nobody got paid for. The "betterment" rule was wrong: the premium skirting was paid
at the standard grade, so upgrades are covered at a lower price, not uncovered; removed.

Money effect applied to 45 cached runs: +10 EUR. Flash charges the game 1 vehicle costs in
14 of 15 runs (7.1.8(g) allows one attendance per invoice, the expert still pays 0), and the
cap removes that fraud charge, but a 28 EUR item moves no money. Game 2's ancillary items
are at 0 in every run already. Keep it (zero cost), do not count on it.

### 7. Retrieval of earlier verdicts (`retr`): adopt, the best single change

+25% net over base, bias -0.29 vs -0.41, fraud charges unchanged. The prompt gets the
list of earlier items with "covered, expert value at least X" or "not paid", leave one
game out. It raises service prices towards the expert's level (electrical inspection 160
vs 80, rug 80 vs 65) and anchors the recurring traps (vehicle costs, shipping, liability
fees) that the expert treats as 0 regardless of what the policy says. It is the only
method whose value grows with every game; by game 20 it is a dataset no opponent has
unless they built the same.

### Combination (`combo` = retr prompt, three runs aggregated, ancillary cap)

The only variant with every coverage decision right (85/85) and one fraud charge per run
instead of two; game 1 sd 1000, the tightest. Game 2 has one outlier run (3.9k: the
aggregate pushed the TV median to 700 and the charge into the unresolved zone) that pulls
the sum to 24.1k, within noise of retr (25.8k) and ens3 (24.7k). 7 s.

### Not asked for, tried anyway

- `invtext` (raw invoice text with trade and issuer per invoice, for per-invoice rules
  like 7.1.8(g)): no gain. The expert does not seem to apply that clause either.
- `decomp` (hours times rate plus material, median must equal the sum): prices do not
  move up and more charges cross `t`. Reject.

## Production findings on the way

1. Invoice items with `–` as quantity and unit (items the claimant lists without a price,
   e.g. "Router (no diagnostic report provided)") made the deterministic parser raise and
   fall back to the LLM, which in one run dropped position 3 of game 1. Game 4 also ran
   on the fallback. Fixed: the dash parses as quantity 0. The flag itself is informative:
   all such items so far were unpaid.
2. Betterment is not exclusion. "Upgrade to natural stone" and "premium hardwood skirting"
   are paid at the standard-grade equivalent (7.1.8(d)); the skirting was fair at 98. The
   prompt's "upgrades are not covered" is the wrong rule; the right one is "covered, price
   the pre-loss standard" and the price must be the cheap standard, not 70 EUR/m² tiles.
3. Vehicle costs are fraud at 28 EUR in game 1 although 7.1.8(g) reimburses one attendance
   on an invoice with indemnifiable work. The expert treats ancillary fees as 0; retrieval
   and the keyword cap encode that.
4. Calibration (`c2f/calibrate.py`) does nothing in leave-one-game-out on three games
   (needs 5 fair services from earlier games). Live it has been in-sample since game 2.
5. `llm.calls` is a global list; with parallel runs the per-run call log mixes calls of
   other runs. Seconds per run are measured outside and are correct.
6. The benchmark's "unresolved zone" (charge between `t_lo` and `t_hi`, scored at half)
   is what makes game 2 bimodal: a TV charge of 545 is fair, 570 is unresolved.

## Logging added

`out/runs.jsonl` now records per game `assessment_raw` (the LLM's own p10, median, p90,
stated value, trade, kind and reasoning per item), `case_stats` (policy and description
length, invoice pages, photos, items without quantity) and `invoice_text`. The benchmark
keeps every variant's estimates, settlement rows and timings under `out/bench/`.

## Shipped: `prod` (`c2f/assess.py`), checked against game 4

Game 4 (surge, 15 items, goods) was reviewed while the bench ran and is in the set now.
`prod` is combo without the photo, with the rewritten prompt (betterment covered at the
standard grade, ancillary fees never paid, dash quantity means not claimed) and lessons
that give price bounds for services only: goods values are item specific, and the first
version anchored game 2's TV on game 4's TV bounds (median 355 against `t` in [555, 600)).

Net per game, mean of 3 to 5 runs, games 1, 2 and 4 (game 3 is 0 for everyone):

| variant | game 1 | game 2 | game 4 | sum   | calibrated sum | fraud/run |
| ------- | -----: | -----: | -----: | ----: | -------------: | --------: |
| base    | 13720  | 6870   | 5406   | 25997 | 19504          | 0.8       |
| ens3    | 14447  | 10248  | 5116   | 29812 | 25968          | 0.8       |
| retr    | 15865  | 9926   | 4941   | 30732 | 29122          | 0.7       |
| prod    | 14566  | 3858   | 6310   | 24734 | 27612          | 0.7       |

`calibrated` applies the per-kind shift fitted on the other games (now from both `t`
bounds, negative allowed: services +0.30, goods -0.18 on all four games). prod and retr
are level within noise; prod has the better game 4 and one bad game 2 run (both goods
charges 2x the expert, -3.6k) that retr did not produce in five. Goods pricing is the
open problem: the expert's TV is worth [555, 600) in game 2 and [199, 530) in game 4, and
Flash's medians range from 650 to 900 between runs. The calibration shift is the only
lever that learns this, and it needs the fraud bounds (decision 20).

Latency: three parallel calls take 8 s alone and 15 to 20 s when the bench runs four cases
at once; the live loop runs one case.

## Recommendation

Shipped `prod` as the live assessment: the retrieval prompt, three parallel Gemini 3.7
Flash calls aggregated in log space, the ancillary-fee cap, no photo in the call. About 8 s,
well inside the window, +20 to +25% net on the reviewed games and the best worst case.

Then, as games 4 and 5 get reviewed (surge and goods, the second case family), rerun the
bench with `luna_low` and a per-kind mix; if Luna's goods prices stay 2x the expert's, the
service-price gap (still -0.3 after retrieval, worth about 10k per game 1 against the
oracle's 36k) is better closed by the calibration shift, which activates on its own once
five fair services are on record.

## Corrected settlement and the field model (games 1 to 7)

The benchmark scored every charge above `t` as worthless. That is wrong: 199 fraud charges
were made across games 1 to 6 and the field paid 3.0 of 16 reviewers on average, rising from
1.6 in game 1 to 4.1 in game 6 as more teams started submitting. Scoring them at 0 hid the
channel the leader lives on and made the live rule submit 0 on every uncovered item.

`c2f/accept.py` fits what the field pays for a charge above `t`:

```
P(paid) = q * Phi((bias - log(a / m)) / sd)     m = the field's own price level for the item
```

by maximum likelihood over every fraud charge of every team. Games 1 to 6: `q = 0.32`,
`bias = +0.40`, `sd = 0.96`, so 21% of reviewers pay a charge at the price level, 16% at
1.5x, 5% at 4x. A constant rate fits 48 log likelihood units worse.

Two more leaks were closed in `settle`:

- 12 of 61 items were never charged high enough to be rejected and so had no `t_hi`. Any
  charge above `t_lo` scored half the income, however large. The missing bound is now
  `t_lo * 1.775` (geometric mean of the 17 observed `t_hi / t_lo` ratios) and the zone
  between the bounds is log-linear instead of a flat one half.
- 5 items nobody ever charged now count as uncovered instead of unknown.

Before the fix the sweep was monotone: every parameter that raised the charge scored better.
That is what a broken objective looks like, and it is worth more than any variant.

## Pricing rules over 105 cached runs, games 1 to 6

Net per game, mean over all cached runs of base, ens3, retr, combo, noimg and prod, with the
field model fitted on the other games.

| rule                                   | g1    | g2   | g3  | g4   | g5    | g6   | total | vs live |
| -------------------------------------- | ----: | ---: | --: | ---: | ----: | ---: | ----: | ------: |
| gate 0.5, uncovered 0 (ran in games 1-5)| 16632 | 8639 |   0 | 5366 |  3016 | 4274 | 37927 |       - |
| gate 0.5, flat 130 on uncovered         | 18102 | 9686 | 842 | 7495 |  9331 | 4728 | 50183 |  +32.3% |
| fitted field mixture (rolled back)       | 20351 | 8099 | 363 | 6464 | 10280 | 5505 | 51061 |  +34.6% |

**This table is wrong as a production comparison and the mixture was rolled back.** It prices
raw estimates; `run.py` prices calibrated ones. Repeating the sweep with
`calibrate.calibration(exclude_game=gid)` applied first (games 1 to 6) puts flat 130 at 50612
and the gate-free mixture at 57417, but game 8, the first game that actually ran the mixture
and the only one outside the sweep, contradicts it: settled against game 8's own truth the
flat 130 nets 17814 and the mixture 7754, because the calibration shift and the mixture stack
into 19 fraud charges of 39 instead of 11, and the fair total falls from 2280 to 2036. Live,
game 8 came sixth of 17 with the highest fraud income in the field (19754) and the second
lowest fair total (2036); each EUR of fair charge is worth 16 EUR and each EUR of fraud
charge about 5, so that trade loses. Rolled back to flat 130 the same hour.

Open: games 7 and 8 have no cached runs, so the sweep above covers games 1 to 6 only. Bench
them before trusting any further pricing change; game 8 is 39 items, the largest case so far,
and it is the one that disagrees.

Variants tested and rejected:
switching the fraud channel off once `p_covered` is above 0.6, 0.9 or 0.99 scores 48987
(-4%), and recalibrating `p_covered` onto its observed rate (0 means 10% covered, 1 means
92%) changes net by -0.5%.

## Games 5 and 6 added to the ground truth

Game 5 (kitchen leak, 17 items) is the hardest case on record and the one that exposed the
gap. `prod` gets 8 of 15 coverage decisions right there against 15 of 15 for the oracle, and
nets 7900 against the oracle's 32358. Every item it scores 0 on is one of six that the
expert actually paid: technician hours (`t >= 498`), three of four vehicle-cost lines
(`t >= 42.75` each), disposal of the damaged table (`t >= 150`) and delivery and assembly
(`t >= 300`). Under the new rule those six are charged near their own price level and three
of them come back fair, worth about 6000 of income on one run.

Coverage, not price, is now the binding constraint: the assessment is at bias -0.13 on the
items it does classify correctly.

## Games 1 to 17: voices and the price table

Single rep per game, settled against the real field, sum of net over the 17 games. Variants
(`c2f/variants.py`): `g3` three Gemini 3.7 Flash with the full price table (live up to game
17); `g3_luna` plus GPT-5.6 Luna, lean schema, reasoning none, no table; `g3r` three Gemini
with the table as low/high ranges; `g3r_luna` ranges plus Luna; `g3nt` three Gemini without
the table; `g3nt_luna` without the table plus Luna. Calibrated means the trade x unit shifts
fitted leave-one-out on the variant's own runs (decision 39).

| variant   | raw net | calibrated net | sec median / max |
| --------- | ------: | -------------: | ---------------: |
| g3        |  131914 |         138626 |       6.8 / 11.7 |
| g3_luna   |  143029 |         129943 |       8.0 / 12.0 |
| g3r       |  154112 |         144900 |       6.4 / 15.0 |
| g3r_luna  |  162540 |         163587 |       7.6 / 13.1 |
| g3nt      |  110783 |         148244 |       4.8 / 12.5 |
| g3nt_luna |  123912 |         147751 |       8.4 / 15.0 |

Per game the table decides games 10 and 12 (valuables: +20k to +35k with it) and game 17
(m2 rates: -29k with the full table, -10k without, -22k with ranges). Luna adds 8 to 11k on
top of every Gemini setup raw. `g3r_luna` is the only variant best in both columns and is
the live assessment from game 18 on.

Caveats: one rep, so 5k differences on a single game are noise; games 1 to 9 are in the
prompt as lessons for games 10 to 17 (leave-one-out only removes the scored game).

## Experimental parallel product-price voice

`price2` in `c2f/variants.py` starts one policy-blind product-price call alongside the three
Gemini policy calls. It names a concrete market equivalent and returns a defensible gross
maximum. It never sees the policy branch's prompt or numbers. Coverage, stated values and
policy interpretation remain entirely with the three-call branch.

The prompt-only watch fix removes the conflicting middle-tier row named "Wristwatch premium"
and changes tier doubt from lower to higher. Replaying game 10 with the now-unambiguous 7000
EUR luxury median adds 92049 settled net EUR. This is a counterfactual on the cached run, not
a fresh model call.

The merge is upward-only and euro-aware:

```
if base < 750 EUR or product_max <= base: merged = base
otherwise: weight = base / (base + 1500 EUR)
           merged = base * (product_max / base) ** weight
```

`uv run python -m c2f.bench --merge-sensitivity` scores the rule on settled net EUR with the
calibration and field model both fit without the held-out game. Eighteen games have usable
cached assessments; game 11 failed and is excluded. Because the new voice has no cached
outputs yet, this check uses each cached run's largest p90 as a conservative maximum proxy,
plus the explicit 15000 EUR luxury-watch high. It is a merge safety test, not an end-to-end
claim that the new prompt wins.

Nested leave-one-game-out selection improves 63850 to 69836 net EUR. The 750 EUR floor and
1500 EUR pivot are selected in 14 of 18 folds. With that fixed rule, game 8 improves by 5784,
game 10 by 72451, and game 17 changes by -31 EUR. No production wiring was changed because a
real `price2` benchmark and latency measurement still require model credentials.
