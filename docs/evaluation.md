# Evaluation timeline

Game-by-game record of what the leaderboard told us and what we changed. Numbers come from
`uv run python -m c2f.review <game_id>` (appended to `out/games.jsonl`); the play loop runs
it automatically while waiting for the next game (a game is scored when the next one starts).

**Scope: games 1 to 17, plus the price-table recalibration that followed them.** Once the
games came every 12.6 minutes, a per-game narrative stopped being writable in the gaps. From
game 18 the record continues as the epoch table and the live outcomes in
[experiments.md](experiments.md) §6, and as the round analyses in [reports/](reports/).

## How we read the leaderboard

`t` is secret, but `transactions?game_id=G&team=T` shows per issuer, reviewer and item the
amount that actually flowed:

- rejected and still paid (`accepted=false, amount>0`): the charge was fair, `t >= a`
- rejected and unpaid (`accepted=false, amount=0`): fraud, `t < a`; the charge itself is
  visible in any row where a reviewer accepted it, else only in our own run log
- all 16 reviewers accepted and amount 0: the team charged 0

Teams that submit nothing have `b = 0` and reject every nonzero charge, so every charge gets
a verdict. Per item `t_lo` = highest fair charge by anyone, `t_hi` = lowest fraud charge.
Check: income = 16 x fair total + sum of fraud charges x acceptances (game 1: 16 x 1206.74 +
639.03 = 19946.87, exact).

## Game 1 (Sat 15:00, pool house water damage, 18 items)

Rank 3 of 17, net 13441 (income 19947, costs 6506). Leader error404 ai net 33436. Only 4
teams submitted anything; 13 teams sat at 0/0 and lost 8274 each in penalties.

| team              | fair charges | fraud items          | income | costs | net   |
| ----------------- | -----------: | -------------------- | -----: | ----: | ----: |
| error404 ai       |         2346 | 4, 8, 14, 16, 17, 18 |  37529 |  4093 | 33436 |
| Bin busy          |         1188 | 8, 11, 16, 17        |  19704 |  6202 | 13502 |
| Claimscabana (us)   |         1207 | 4, 8, 16, 17         |  19947 |  6506 | 13441 |
| Non Deterministic |          776 | 3, 4, 5, 8           |  12408 |  6725 |  5683 |

What the bounds say about us:

- Our medians are far too low. On the 9 items we charged fairly, `log(t_lo / median)` has
  mean +0.51 (range -0.21 to +1.11), and `t_lo` is only a lower bound. error404 charged
  about 2x our median on rug cleaning (123 vs 65), electrical inspection (228 vs 120), final
  cleaning (182 vs 75), moisture measurement (228 vs 80), room drying (606 vs 200) and every
  one was paid by all 16 opponents. Income is linear in fair charges, so this halved our
  income.
- Coverage misses cost us item 4: "Upgrade to high-quality natural stone floor" charged at
  678 with p_covered 1.0. Betterment, fraud for all four teams, `t` probably 0. Items 16 and
  17 (condensation dryer, drying fan next to a room drying line) and 8 (vehicle costs) were
  fraud for everyone who charged them: double billing and ancillary fees.
- As reviewer we rejected every fair charge of error404: 14 penalties, 1849 EUR of our 6506
  costs. Our `b` sat at 1.1x median while fair charges went up to 3x. Wrong accepts cost 348.
- Timing fine: 9.4 s from key to submission.

Changes after game 1 (branch `steffen/game-eval`):

1. `c2f/review.py`: reconstruct verdicts and `t` bounds from the leaderboard, grade our
   `a`, `b` and medians, log to `out/games.jsonl`. Runs inside `play` between games.
2. `c2f/calibrate.py`: shift every median by the mean `log(t_lo / median)` over reviewed
   items of the same kind (service or goods, a new field in the assessment; +0.51 for
   services after game 1, capped at 0.8, none for a kind with fewer than 5 observations)
   and floor sigma at the residual spread (0.42). Both are recomputed from
   `out/games.jsonl` before every run. On game 1 this would have raised charges to about
   1.1x the raw median and `b` to 1.3x `a`.
3. `c2f/fit.py`: transactions were paginated at 100 rows of 576; now fetched in one page.
   Residuals use the calibrated median. The fit after game 1 gives `limit_bias = -1`, which
   correctly makes the charge rule fair-only: fraud cannot pay against 13 teams with `b = 0`.
4. Assess prompt: betterment wording ("premium", "upgrade to"), duplicate equipment next to
   a service line, and vehicle or ancillary fees lower p_covered.

Open: the calibration is in-sample on one case. Watch `log(t_lo / median)` per game; if it
stays near 0 after the shift, the shift is right. If our charges start coming back as fraud,
lower `MAX_SHIFT`.

## Game 2 (Sat 15:12, surge damage to TV and speakers, 7 items)

Rank 2 of 17, net 23797 (income 33066, costs 9270). Leader error404 ai net 38239. 10 teams
charged something this time. Run with the game 1 code.

- Coverage was right on every item: shipping, installation, two warranty or liability fees
  and vehicle costs were fraud for every team that charged them (t = 0 suspects), we
  charged 0. Non Deterministic charged all 7 and had all 7 rejected as fraud.
- Both charges fair: speaker 287 with `t` in [310, 425), TV 533 with `t` in [555, 600).
  Here the raw medians (350, 650) were slightly above `t`: `log(t_lo / median)` -0.14.
  A service-style +0.51 shift would have made the TV charge fraud. Hence the per-kind
  calibration: goods get no shift until they have 5 observations.
- Review: 155 in penalties (speaker charges above our `b` of 301), no wrong accepts.
  error404 lost 7696 in costs, mostly on the same items.
- The gap to error404 (income 45935 vs 33066) is still the height of fair charges: their
  speaker charge was 310 and TV 555, ours 287 and 533, and they were paid by 16 teams each.

## Game 4 (Sat 15:38, surge damage to TV, speakers and AV receiver, 15 items)

Rank 2 of 17, net 27644 (income 45487, costs 17843). Leader error404 ai net 48769. Run
with the game 1 code (the parser fell back to the LLM because of dash quantities).

- Goods were priced above t this time: TV charged 546, fraud, t in [199, 530); speaker
  358, fraud, t in [229.5, 335); AV receiver 390 fair with t >= 532.5. In game 2 the same
  kind of TV had t in [555, 600). The expert's goods prices vary by case; our median for
  the TV (700) and speaker (450) were too high, the receiver (500) too low.
- Diagnostic inspection and surge report charged 208, fraud at 45: the expert treats
  report and inspection fees on this case family like ancillary fees. Vehicle costs
  charged again (46, fraud).
- Review costs were the damage: wrong accepts 1199 (TV), 1536 (speaker), 721 (diagnostic
  report), 225 (vehicle costs); penalties 527 on the receiver. Our `b` for goods sat 25%
  above a median that was itself above t.
- Ten items correctly at 0, including every dash-quantity item.

Changes after game 4 (branch `steffen/strategy-bench`): assessment rebuilt on the
benchmark (decision 18), calibration with both bounds and negative shifts (decision 20),
dash quantities (decision 21). With games 1 to 4 the fitted shifts are services +0.30,
goods -0.18.

## Games 5 to 9 (Sat 15:50 to 16:40)

All rank 2. Per game net +997, +7241, +9291, +28146, 0 (game 9 was scored together with
game 8). Game 8 (39 items, 24 fraud) is the best single round so far: 86k income on a big
craftsman invoice.

## Games 10 to 17: the three losing rounds and the last one

Per-game net from the cumulative leaderboard: game 10 -37893 (rank 5), 11 -36017 (rank 7),
12 -13096, 13 +6206, 14 +1685, 15 +6660, 16 +390, 17 -44462 (rank 9).

- Game 10 (robbery, 6 items). One item: "Compensation for stolen watch (premium
  replacement)". Median 1392, `t >= 7225`. Charged 1261 (fair, 5x too low), `b = 980`
  rejected 9 of 12 fair charges: 19.5k penalties. Cash item the same (`t >= 404`, `b = 211`).
  Coverage right on every item.
- Game 11 (22 items). No submission. The LLM extraction skipped position 12, the strict
  position check raised three times, then the window closed (403). `b = 0` on all items:
  24k penalties, no income. Fixed in #16 (gaps in numbering allowed).
- Game 12 (washing machine and painting, 12 items). Craftsman lines 1 to 6 priced 1.5 to 2x
  above t (all fraud, 3.9k wrong accepts because `b >= a`), painting lines 3x below t
  (restoration 764 vs `t >= 2321`, conservatory drying 374 vs 650, assessment 206 vs 400):
  11k penalties.
- Game 17 (water damage, floor and drying, 20 items, 6.5 s). Income 46.6k, costs 91k.
  Under-estimates on the big craftsman lines: floor removal 745 vs `t >= 1690`, borehole
  drying 363 vs 1014, damage assessment 224 vs 620, skilled worker hours 260 vs 380. With
  `b = 1.06 a` we rejected 11 to 12 of 12 to 14 fair charges per line: 20.6k penalties.
  Over-estimates on four lines (large-area drying 4267 vs `t < 2732`, kitchen disinfection
  456 vs 197, measurement technician 285 vs 274, waste disposal 162 vs 88): no income and
  7.1k wrong accepts. Coverage right (items 6, 10, 20 were `t = 0` for everyone).

What the 17 games say together:

- Replaying every incoming charge against `b = k x median`: k = 0.91 (live) loses 98k,
  k = 1.5 111k, k = 2 122k, accept-all 150k. Penalties fall, wrong accepts rise one for one.
  The limit rule is not the lever; the median is.
- `log(t_lo / median)` over 141 items: p25 -0.21, median +0.13, p75 +0.56, p90 +0.89. Wrong
  in both directions, item by item. Hourly lines are right (residual spread 0.2 around 0).
  Flat drying rates sit at +0.41, plumbing pieces at +0.42, drying pieces at -0.43,
  valuables at +0.6: the unit separates errors the trade shift averaged away.
- The three Gemini calls are not an ensemble. When all three agreed within 5% (41 items)
  the median log error was 0.43 and 51% were off by more than 0.4; when they disagreed, 0.29
  and 39%. The price table pins them to the same number (game 17 item 8: 82.8 m2 x 9 EUR
  "Altbelag entfernen" = 745 three times, `t >= 1690`; item 16: 121.9 x 45 = 5486, `t < 2732`).
- Valuables without a stated value (games 10 and 12): accept-all would have cost 16k on
  those items against 28k with the live rule.

Changes after game 17 (branch `steffen/luna-voice`): GPT-5.6 Luna as a fourth blind voice
without the price table, median aggregation, a deadline for slow voices, calibration per
trade and unit, a 4x limit on valuables. Bench in `docs/bench.md`.

## Price table recalibration (after game 17)

Every covered historical item (games 1 to 17, `out/games.jsonl`) was matched by hand to its
row in `data/prices.csv` and the per-unit `t` bounds compared with the table median.
Hourly rates, Spachteln, Trockenbau, Spuelkasten, Klimageraet, Raumtrocknung, Luefter and
Seitenkanal were right within 20%. Wrong rows, corrected in this pass:

| row                                  | was | observed t per unit          | now |
| ------------------------------------ | --: | ---------------------------- | --: |
| Altbelag entfernen (m2)              |   9 | 29-34, 32-37, >= 20          |  28 |
| Sockelleiste demontieren (lfm)       |   5 | 9.4-10.8                     |  10 |
| Anfahrtspauschale                    |  35 | 63-90 (cap 70 net = 83)      |  75 |
| Leckortung Pauschale                 | 300 | 402-460 on five cases        | 430 |
| Feuchtigkeitsmessung                 | 140 | 150-230                      | 200 |
| Bautrockner Miete                    |  40 | 49-100                       |  65 |
| Diagnose Ueberspannung               |  85 | 114-133                      | 120 |
| Rohrbruch reparieren Pauschale       | 400 | 130-180                      | 160 |
| Entsorgung Container                 | 220 | 56-88                        |  75 |
| Daemmschichttrocknung (m2)           |  45 | 21-22                        |  22 |
| Spezialreinigung nach Wasserschaden  |  15 | 7.2-7.9                      |   8 |

52 rows added for item types that had no row and were guessed low by the LLM (damage
assessment >= 620, drying boreholes >= 92 each, cavity drying 509-619, pipe exposure
177-204, furniture delivery and assembly >= 300, tree removal 863-1076, billiard work,
material surcharge 150-170, disposal and transport flat rates). Values are the midpoint of
the observed bounds, or 1.1 x `t_lo` when only the lower bound is known. The restaurierung
and wertsachen rows were fitted after games 10 and 12 and are not independently validated.
