# Charge level audit

Written 2026-08-23, 00:40 local, after game 43 of 100. We are rank 6 at **-71,051** net, eyay leads at
**+238,543**. Games 40 and 41 alone were -111k (rank 4 to 7). Scope: the pricing layer, the charge rule
`a` and the calibration that feeds it (`c2f/pricing.py`, `c2f/calibrate.py`). The high-value estimate
itself is being worked on separately; section 8 is the handoff list for that work.

Data: `out/games.jsonl` (games 1 to 43) joined with the raw per-voice outputs in `out/runs.jsonl`
(three Gemini voices from game 6, plus Luna from game 20). Every candidate charge is settled two
ways: with the repo's `c2f.backtest` (walk-forward, brackets from the other teams only, fitted
`r(a)`), and with a second harness that uses each reviewer's reconstructed limit bracket and, where
stated, our own verdict in the bracket. Scripts in the session scratchpad, not in the repo.

## 1. The note, answered

| idea | measured | result | verdict |
| --- | --- | --- | --- |
| lower `a` by a constant, eyay's level | every charge x k, games 7 to 39 (report) and games 6 to 42 (both harnesses) | flat between 0.85 and 1.0; every apparent gain is three single items (section 3) | no |
| heuristic: hourly lines at 0.8x | report section 5 | +11k to +14k on 11 to 18 items, Myerson optimum at the measured 0.2 spread | yes, unchanged |
| heuristic: discount by voice disagreement (Myerson with the between-voice spread) | spread predicts error well (section 3), settled gain is one item | no as a rule; keep the signal | no |
| other statistics: min, p10, p75, max, 2nd highest of the voices | section 4 | min +12k to +17k, one item; max -123k | no |
| average instead of median | section 4 | geometric mean -7.5k, arithmetic mean -12.9k | no |
| nearest neighbour on recurring items (48% of lines recur) | section 6 | -42k as the estimator; +13k as a disagreement guard on 5 items | not as estimator |
| **calibration shifts fitted on games played with the current voices only** | section 5 | **+41k walk-forward, +28k of it in games 34 to 42**; games 40 and 41 were the shipped shifts at work | **ship** |

## 2. The answer in short

- **The level of `a` is not a lever.** Conditional on our own median, the truth sits at 1.1x with a
  p25 to p75 of 0.76 to 1.59 on lines above 600 EUR. Every multiplier, aggregator and discount rule
  is flat once three single items are taken out. The report's finding stands with voice-level data.
- **The live loss is the calibration, not the estimate.** In games 34 to 42 the raw voice medians
  settle at 312k and the calibrated ones at 230k: **-82k**. The `wertsachen_kunst` shift was +0.58
  (factor 1.79) from game 20 to game 41, fitted on the old prompt's game-10 watch and game-12
  painting lines, and it turned a fair 7,500 into a fraud 13,417 on the game-41 watch (t in
  [11,131, 13,417)): 120k to 178k of income on one line. It flipped to -0.13 the moment game 41 was
  reviewed. The same mechanism put a 1.32x on twelve plumbing parts in games 34 and 35 and 1.79x on
  the painting lines in game 40.
- **Consensus is not accuracy on expensive lines.** For t >= 600 both models sit 1.5x below the
  truth and their residuals correlate 0.49 (0.65 when our median is above 600); below 200 EUR the
  correlation is 0.08. The log-median of correlated voices is a shared prior. No aggregation
  statistic changes that; only a different input does, which is the estimate work, not ours.
- **There is a system to the failure, in three layers.** The old prompt under-priced big lines
  (haircuts, table anchors: 190k of the 273k big-line shortfall is games 7 to 17). The calibration
  learned that bias as trade x unit shifts. The prompt was fixed, the shifts were not, so they now
  push correct estimates over t. The fix for the old failure became the new failure.

## 3. Why the level of `a` is not a lever

Every item above the coverage gate with voices logged, charge = k x the calibrated median, settled
against the real field. Games 6 to 42, 260 items. "top 3" is the share of the total that sits in
three single items.

| rule | 6 to 19 | 20 to 33 | 34 to 41 | total | top 3 items |
| --- | ---: | ---: | ---: | ---: | ---: |
| median, shipped | 0 | 0 | 0 | 0 | |
| flat 0.90 | -8,836 | +29,925 | +129,363 | +143,972 | g41p3 +111,961, g29p2 +15,000, g22p1 +13,461 |
| flat 0.85 | -12,132 | +29,648 | +179,735 | +187,341 | g41p3 +160,068, g29p2 +15,000, g22p1 +12,658 |
| flat 0.75 | -32,670 | +24,445 | +180,695 | +154,886 | g41p3 +160,998, g29p2 +15,000, g40p11 +12,786 |
| min of voices | -12,271 | +22,745 | +7,128 | +16,696 | g29p2 +15,000, g34p8 +9,087, g6p1 +6,716 |
| median x exp(-1.0 x voice sd) | -4,615 | +15,650 | +117,071 | +127,193 | g41p3 +109,205, g29p2 +15,000, g34p8 +9,862 |
| Myerson on the voice sd | -15,342 | +30,795 | +187,646 | +192,216 | g41p3 +169,037, g29p2 +15,000, g22p1 +12,497 |

Net of the three items every row is between -14k and +12k, inside the noise of the report's own
sweep (0.85x: -6k over games 7 to 39). g41p3 is the calibrated watch (section 5); g29p2 and g22p1
are t = 0 items (boiler, air conditioning unit the expert never paid) where a lower fraud charge
collects more acceptances. With the other teams' bracket only, the g41p3 term shrinks to 31k to 45k
because the harness closes the open bracket at 1.61x and credits our 13,417 as 61% fair; the
conclusion is the same either way.

The voice spread does carry information, which is why the discount rules look tempting:

| between-voice sd (log) | items | median abs error of the median | crossed t |
| --- | ---: | ---: | ---: |
| under 0.10 | 53 | 0.18 | 19% |
| 0.10 to 0.25 | 39 | 0.33 | 36% |
| 0.25 to 0.50 | 28 | 0.30 | 29% |
| 0.50 and up | 19 | 0.70 | 53% |

It does not pay because the field cushions a crossing: the share of reviewers that pays a fraud
charge is 22% below 200 EUR, 23% at 200 to 600, 19% at 600 to 1,500, 28% at 1,500 to 4,000 and 18%
above 4,000 (mean fraud income 1.9x the charge there against 3 to 4x below). The discount is paid
on every fair line; the crossing it avoids is paid back by a quarter of the field. Only above about
4,000 EUR does the cushion go, and there the data is six items.

## 4. Expensive lines: consensus is not accuracy

Residual log(t_mid / voice median) per model, covered calls with a proven bracket, games 20 to 41:

| items | model | voice-items | mean | sd | corr of residuals, Gemini median vs Luna |
| --- | --- | ---: | ---: | ---: | ---: |
| all (126) | Gemini | 369 | +0.12 | 0.60 | 0.30 |
| | Luna | 122 | +0.18 | 0.62 | |
| t_mid >= 600 (22) | Gemini | 62 | **+0.39** | 0.75 | **0.49** |
| | Luna | 20 | **+0.37** | 0.49 | |
| t_mid < 200 (63) | Gemini | 188 | -0.08 | 0.47 | 0.08 |
| | Luna | 61 | +0.13 | 0.70 | |
| our median >= 600 (21) | Gemini | 57 | +0.09 | 0.52 | **0.65** |
| | Luna | 19 | +0.20 | 0.55 | |

On small lines the voices are independent and roughly unbiased, and the median works. On expensive
lines both models miss low by the same amount and in the same direction on the same items. Luna is
closer to t than the Gemini median on 62 of 122 items, a coin flip.

What we can see before submitting is our median, not t. Conditional on it (covered calls, games 7
to 41, bracket from the other teams):

| our median | items | t / median, geo. mean | p25 | p50 | p75 | fair | crossed t | t > 2x median |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| under 60 | 26 | 1.56 | 1.14 | 1.45 | 2.52 | 69% | 12% | 27% |
| 60 to 200 | 89 | 1.34 | 0.84 | 1.28 | 1.82 | 57% | 20% | 16% |
| 200 to 600 | 73 | 1.06 | 0.75 | 1.08 | 1.45 | 41% | 32% | 7% |
| 600 to 1,500 | 30 | 1.11 | 0.76 | 1.08 | 1.59 | 40% | 23% | 17% |
| 1,500 and up | 4 | 0.54 | 0.45 | 0.49 | 0.63 | 0% | 75% | 0% |

Regression of log t on log median: slope 0.82, residual sd 0.52. The report's slope of 0.85 is the
other regression (charge on truth); both are the same noisy estimator seen from two sides. Above
600 there is no level to correct, only dispersion: a quarter of those lines want 0.76x and a quarter
want 1.59x, and the settled curve in that bucket is bimodal (0.8x +10.9k, 1.25x +6.6k, both on 30
items). Aggregators over the same voices (games 20 to 41, 126 items, calibration factor kept):

| aggregator | settled vs log-median | fair | crossed |
| --- | ---: | ---: | ---: |
| log-median (shipped) | 0 | 40% | 34% |
| geometric mean | -7,549 | 40% | 32% |
| arithmetic mean | -12,890 | 38% | 36% |
| p75 of the voices | -28,735 | 35% | 38% |
| max | -123,045 | 24% | 51% |
| min | +12,497 | 63% | 18% |
| Luna only | +613 | 46% | 30% |
| Luna weighted 2x | +2,170 | 41% | 29% |

The mean is pulled by the one high voice on small lines and changes nothing on expensive ones,
where the voices agree on the wrong number. Lost fair income on lines worth 600 or more, 16 x
(t_lo - a) where we charged below t_lo: 273k, of which 190k in games 7 to 17, 64k in 18 to 33 and
19k in 34 to 41. The under-pricing problem has largely left the current pipeline. What it left
behind is the other side:

| item | median raw | median calibrated | charged | t bracket | fair income forgone at t_lo |
| --- | ---: | ---: | ---: | ---: | ---: |
| g41p3 Compensation for robbery damage | 7,500 | 13,417 | 13,417 | [11,131, 13,417) | 178,094 |
| g27p3 Compensation for robbery damage | 8,986 | 8,986 | 12,000 | [3,000, 3,022) | 48,000 |
| g17p16 Large-area drying, 121.9 m2 | 5,486 | 5,486 | 4,267 | [2,600, 2,732) | 41,594 |
| g40p12 Full restoration of the painting | 2,750 | 4,918 | 3,688 | [2,137, 2,880) | 34,188 |
| g24p2 Strip-out and drying, guest WC | 1,300 | 1,300 | 1,676 | [1,365, 1,995) | 21,840 |
| g40p11 Conservatory drying of the painting | 650 | 1,162 | 1,162 | [900, 1,366) | 14,400 |

## 5. The live failure: calibration shifts from the old estimator

Raw voice median against the calibrated median actually priced, settled with reviewer brackets and
our own verdict, covered calls:

| games | items | raw | calibrated | difference | items moved by more than 30% | their settled change |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 7 to 19 | 106 | 344,661 | 344,661 | 0 | 0 | 0 |
| 20 to 33 | 72 | 260,241 | 251,268 | -8,973 | 8 | -10,079 |
| 34 to 42 | 81 | 312,460 | 230,197 | **-82,263** | 22 | **-141,809** |

The 22 items: the watch (1.79x, -120k), the four painting-case service lines in game 40 (transport,
assessment, conservatory drying, return transport: 1.60 to 1.79x, -18k, three of four crossed t),
a TV set in game 32 (1.80x, -5k), twelve plumbing parts and materials in games 34 and 35 (1.32x,
-7k, all crossed), a drying assessment in game 33 (1.41x, -6.6k). The two items the shifts helped
are worth +5k together.

Anatomy of g41p3. Voices 9,500 / 7,500 / 7,500 / 7,500, raw median 7,500, p_covered 1.0. Trade
`wertsachen_kunst` (the regex matches watch, painting, jewel, designer, luxury), unit `stk`, shift
+0.582, calibrated median 13,416.51, charged as is. The field's fair charges: 11,131 (OPUSMOPUS),
9,585 (eyay), 8,910 (error404), 6,703, 4,771, 3,826. Ours was rejected by all 16; the raw median
would have been paid by all 16 (120k). As reviewer the 3,000 cap rejected seven fair charges for
26.7k of penalties. Game net -84,949.

How the shift got there (`trade_shifts.wertsachen_kunst` as logged before each run):

| game | 17 | 20 | 27 | 33 | 37 | 41 | 42 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| trade shift | +0.32 | +0.49 | +0.47 | +0.48 | +0.46 | +0.48 | **-0.13** |
| trade x stk shift | | +0.60 | +0.59 | +0.59 | +0.58 | +0.58 | -0.13 |

`calibrate.py` takes the median residual per trade and per trade x unit over every reviewed game,
with a three-item minimum. Games 1 to 17 were priced by a prompt with a betterment haircut and the
full price table; games 18 on by the current voices. The valuables group held the game-10 watch
(residual +1.6), the game-12 painting lines (+0.6 to +1.1) and little else, so its median was the
old prompt's bias until game 41 added one large negative residual and flipped it. Decision 39
states the rule ("residuals of the live prompt applied to a different prompt double count what
that prompt already fixed") and applied it to the bench; the live calibration never got it. The
plumbing factor is the same story: pieces at +0.42 in games 13 to 15 under the old prompt, -0.25
under the current one.

The repo's own harness, walk-forward, games 7 to 42:

| calibration | net | vs shipped | 7 to 19 | 20 to 33 | 34 to 42 |
| --- | ---: | ---: | ---: | ---: | ---: |
| shipped (all games) | 120,290 | 0 | 0 | 0 | 0 |
| every shift zeroed, spread kept | 151,659 | +31,369 | +1,348 | +21,554 | +8,468 |
| **residuals from games 20 on only** | **161,186** | **+40,897** | -9,021 | +21,714 | **+28,204** |
| residuals from games 18 on only | 159,985 | +39,695 | -2,026 | +17,594 | +24,128 |
| only the valuables shift removed | 119,253 | -1,037 | +2,401 | +551 | -3,989 |

The 7 to 19 column of the restricted variants is priced with later games' residuals and is not a
live number; the 20 to 42 columns are. Restricting beats zeroing because the current-era residuals
carry real signal with the opposite sign: fitted on games 20 to 43 the live shifts would be
`sanitaer/stk` -0.25 (shipped +0.28 at game 34), `elektronik` -0.22, `wertsachen_kunst` -0.17,
`goods` -0.26. Removing the valuables shift alone does nothing in this harness because it credits
the 13,417 as 61% fair and keeps the plumbing factor. Both restricted variants clear the 5,000 EUR
materiality bar of decision 55.

## 6. Is there a system to the failure?

1. **Old estimator, games 7 to 17.** Insurer-style haircuts on replacement goods (watch 1,392 vs
   t >= 7,225; air conditioning 1,425 vs >= 2,345), price-table rows a third of market (linoleum
   removal 9 vs 20 per m2), relatedness read as exclusion on labour. 190k of the 273k big-line
   shortfall. Fixed by decisions 32 to 37 and the table recalibration; this is the report's story.
2. **The calibration learned that era and applied it to the next.** Section 5. Games 32 to 41,
   -82k in the settlement, -111k on the leaderboard in games 40 and 41. This is our knob and it is
   one constant.
3. **Structural, still live, on the estimate side.** Equipment lines priced per day when the expert
   pays per deployment (room dryer unit 65 and 72 vs t >= 359 and >= 473, games 35 and 37, Luna said
   400 both times, the three Gemini voices 75); supply-and-lay m2 lines where three Gemini voices
   anchor on one table row and Luna is right (floor tiles 280 x3 vs 880, t >= 877); premium and
   upgrade lines, where the expert pays nothing (natural stone upgrade, premium wall tiles), the
   standard grade (natural stone, game 19) or the premium itself (designer floor tiles, game 37)
   depending on the policy; and lines whose t is a policy number rather than a price.
4. **Policy-number lines.** "Compensation for robbery damage" has appeared in games 10, 27 and 41.
   The policy text carries `[amount]` placeholders, so the number is not extractable: game 27 settled
   at the standard per-item sub-limit (t in [3,000, 3,022), no valuables schedule), game 41 at the
   valuation on a schedule (t in [11,131, 13,417)). The voices' 7,500 was a sensible fair charge in
   both settings; the only pricing-side rule is not to inflate it. Expect the template again.

Recurrence is general: 48% of lines from game 10 on have a near-duplicate in an earlier game (token
Jaccard 0.6 or more, same unit class). The expert's per-unit value on the repeat is within 20% of the
earlier one 56% of the time and within 50% 71% of the time (our median: 33% within 20%), so the
templates vary their numbers and the earlier t_lo x quantity is fair on the repeat only 51% of the
time. As an estimator it loses 42k against the shipped median on 97 matched items. As a detector it
works: on the 5 items where the earlier per-unit value was more than twice our median (the dryer
units, a table delivery, a disposal line) charging 0.9x the earlier value gains 13k.

## 7. What to ship on the pricing knob

1. **Calibrate on games 20 on only.** One constant in `calibrate.residuals` (skip games before the
   current voices), +41k walk-forward, +28k of it in the last nine games; the zeroed variant is the
   fallback at +31k. Rule to write down: residuals from before a prompt or voice change are not
   evidence about the estimator after it. Re-run `uv run python -m c2f.backtest` before merging.
2. **Hourly lines at 0.8x the median** (report, section 5). Unchanged.
3. **Optional, small: the disagreement guard.** When a near-duplicate line from an earlier game has
   a proven per-unit value above twice our median, charge 0.9x that value times quantity. +13k on 5
   items; needs the matcher and a test, and the 22 items on the other side (earlier value below half
   our median) are mostly the calibration artefacts of section 5, so do not mirror it downward until
   those are gone.
4. **Do not:** scale every charge (flat between 0.85 and 1.0, loses below), charge the mean or any
   upper statistic of the voices, copy eyay's level, or add a size-dependent discount (neutral once
   g41p3 is priced by rule 1; the six items above 4,000 EUR are too few to fit).

## 8. Handoff for the estimate work

- Per-deployment equipment lines: "Room dryer unit" and similar rental lines are paid per deployment
  (359 to 473), the table rows are per day. Two games, same miss, Luna right both times.
- Supply-and-lay m2 lines: one table row anchors all three Gemini voices (280 x3 on 8 m2 of tiles
  against t >= 877); the blind voice had it.
- Premium and upgrade wording is policy-dependent (section 6, item 3); the flat "standard grade"
  instruction is wrong one time in three.
- The lessons block is the last 40 verdict lines of 481: at game 41 it spanned games 36 to 40. A
  retrieval by description similarity would put the dryer-unit and leak-detection verdicts in front
  of every repeat; note that game 37 had the dryer lesson in the prompt and the Gemini voices still
  priced from the table, so the lesson needs to outrank the table row.
- Valuables: with no schedule the per-item sub-limit (3,000 in game 27) binds; with a schedule the
  valuation does, and it is not in the text. 7,500 to 9,500 is the right order for an "expensive
  watch"; the sub-limit case wants the charge at the limit.

## 9. Method and caveats

- Brackets: `t_lo` is the highest fair charge, `t_hi` the lowest fraud charge. The repo harness uses
  the other teams only and closes an open bracket at 1.61x; the second harness adds our own verdict
  where it is known and settles fraud income from each reviewer's reconstructed limit bracket.
  Where the two disagree the difference is g41p3 (61% fair in the first, 0% in the second); the
  report's convention was built for team comparison, the second for counterfactuals on our own
  charges, and the note says which one a number comes from.
- Every sweep is dominated by a handful of items. The tables name them; a rule whose gain
  disappears when three items are removed is not a rule.
- Voice-level data exists from game 6 (three Gemini) and game 20 (plus Luna); conditional tables
  use games 7 to 41 or 20 to 41 as stated. 22 covered lines above 600 EUR in the four-voice era is a
  small sample; the correlation and the bias direction are the robust part, the magnitudes are not.
- The walk-forward numbers for the restricted calibration in games 7 to 19 use residuals from later
  games and are reported only for completeness.
