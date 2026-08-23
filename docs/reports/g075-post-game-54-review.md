# What changed at game 54, and what the 21 games since have taught us

Written 2026-08-23, 07:00 local, after game 75 of 100. We are **rank 3 at +146,696** net, error404 ai
leads at +316,339. At game 54 we were rank 4 at +48,966 and the leader was eyay at +282,424, so the
gap to the top has closed from 233,457 to 169,643.

Scope: games 55 to 75, the first 21 games priced by the changed pipeline, against games 40 to 54 and
20 to 39 as the two comparison windows. Data: `out/games.jsonl` joined with `out/runs.jsonl`. Every
counterfactual is settled with the repo's own harness (`c2f.backtest`, walk-forward, brackets from
the other teams only, `r(a)` fitted on the other games), so the numbers here and the numbers a sweep
prints cannot disagree. Scripts in the session scratchpad.

## 1. What actually changed

Three things landed within an hour, and they are bundled in the record:

| change | live from | PR |
| --- | --- | --- |
| Calibration stops shifting the median, keeps only the spread | game 54 | #45 |
| Line recall: the expert's earlier verdicts attached to the line they are about | game 55 (`line-recall-v1`) | #44 |
| Full case submission window, per-item policy cap instead of the valuables hacks | games 49 to 53 | #40, #43 |

The run records confirm the first: `trade_shifts` has nine entries through game 53 and zero from
game 54 on.

## 2. The result

| window | games | net | net per game | rank at the end |
| --- | ---: | ---: | ---: | ---: |
| 20 to 39 | 20 | +42,499 | +2,125 | 4 |
| 40 to 54 | 15 | +46,470 | +3,098 | 4 |
| **55 to 75** | **21** | **+97,730** | **+4,654** | **3** |
| 68 to 75 | 8 | +74,340 | +9,292 | 3 |

Against the field over the same 21 games, from each team's own standings delta:

| team | net 55 to 75 | income | costs | cumulative net |
| --- | ---: | ---: | ---: | ---: |
| error404 ai | +200,710 | 712,852 | 512,142 | +316,339 |
| Teamers | +127,073 | 650,427 | 523,355 | -211,959 |
| **Codacabana** | **+97,730** | **614,809** | **517,080** | **+146,696** |
| Bin busy | +92,730 | 599,110 | 506,380 | -88,416 |
| eyay | +27,614 | 553,414 | 525,800 | +310,038 |
| everyone else | negative | | | |

Third best in the window, and we out-earned the team that had led for forty games by 3.5x.

## 3. The estimator is what improved

Median absolute log residual of our median against `t_lo`, items where the field proved a bound and
where our own charge is not the bound (otherwise we grade our own homework):

| window | items | median &#124;log(m / t_lo)&#124; | our charge crossed `t` | bias on lines with t_lo >= 600 |
| --- | ---: | ---: | ---: | ---: |
| 20 to 39 | 105 | 0.28 | 29% | -0.08 |
| 40 to 54 | 117 | 0.35 | 39% | -0.00 |
| 55 to 75 | 104 | 0.24 | 20% | -0.35 |
| 68 to 75 | 63 | 0.16 | 13% | -0.89 |

The crossing rate has halved. That is the calibration shifts leaving: they were fitted on the old
prompt's residuals and pushed correct estimates over `t` (charge level audit, section 5).

**Line recall is not what moved the numbers.** Split the same residual by whether the recall block
fires for that line:

| window | recall fires | no match |
| --- | ---: | ---: |
| 40 to 54 (recall not live) | 0.23 (n=77) | 0.75 (n=40) |
| 55 to 75 (recall live) | 0.19 (n=75) | 0.59 (n=29) |

The lines recall fires on improved by 0.04; the lines it never sees improved by 0.16. Recurring lines
were already the easy ones. Difference in differences puts the gain on the shift removal, which
touches every item, not on recall, which touches half of them. Recall may still be paying on the
tail rather than the median; this window cannot show it.

## 4. Where the money is now: income, not the limit

Settled over games 55 to 75, 219 items:

| | value |
| --- | ---: |
| income we earned | 677,444 |
| income at the oracle charge `a = t_lo` | 977,692 |
| **income headroom** | **+300,248** |
| cost we paid | 523,080 |
| cost if we rejected every incoming charge | 524,937 |
| cost if we accepted every incoming charge | 643,587 |
| cost at the oracle limit `b = t_lo` | 349,958 |
| **cost headroom** | **+173,122** |

Two facts follow, and they are the shape of the whole game:

1. **Our acceptance limit is worth 1,857 EUR against rejecting everything.** Over 21 games. It was
   *worse* than reject-all in the two earlier windows (-8,485 over games 40 to 54, -38,732 over 20 to
   39), so it has only just crossed into being useful at all. Every constant in the limit rule is
   inert: the spread cap, `REJECT_BELOW` and the coverage gate all settle to exactly the shipped net
   when swept, because `own_charge` pins `b` to the median on every covered item and the coverage
   call alone decides between `b = median` and `b = 0`.
2. **Costs barely vary across the field, income varies fourfold.** Over the same 21 games the field's
   costs run 487k to 607k (1.24x); its income runs 173k to 713k (4.1x). Our entire gap to error404 ai
   in the window is income: they earned 98k more and paid 5k less.

The whole gap to the leader is on the issuer side. Any further work on `b` is playing for a fraction
of a lever that is already 99% exhausted against a trivial baseline.

## 5. What the income headroom is made of

| group | items | our income | oracle income | gap |
| --- | ---: | ---: | ---: | ---: |
| truth covered, we called it covered | 96 | 423,939 | 688,471 | +264,532 |
| truth covered, we called it uncovered | 29 | 150,291 | 289,221 | +138,929 |
| truth `t = 0`, we called it covered | 22 | 54,711 | 0 | -54,711 |
| truth `t = 0`, we called it uncovered | 72 | 48,502 | 0 | -48,502 |

By item size, covered lines only:

| `t_lo` | items | gap | median `a / t_lo` |
| --- | ---: | ---: | ---: |
| under 200 | 62 | +21,301 | 1.00 |
| 200 to 600 | 35 | +65,269 | 0.82 |
| 600 to 1,500 | 20 | +108,979 | 0.82 |
| 1,500 and up | 8 | +207,911 | **0.63** |

**We under-price replacement goods, and the error grows with the item.** The ten largest income gaps
are almost all theft and replacement lines: stolen jewellery charged at 190 against `t >= 2,234`,
stolen clothing at 275 against 1,555, household contents at 600 against 2,207, a laptop at 450
against 1,256, a laptop screen repair at 210 against 1,125. This is the *old* failure mode from games
7 to 17 (insurer-style haircuts on replacement goods) coming back, because the calibration shifts had
been silently compensating for it and are now gone. Removing them was still right: the shifts cost
more on the crossings than they earned here.

The two bottom rows are worth keeping in view: 103,213 EUR of income, 15% of the window's total, came
from lines the expert paid nothing for. Rejected fraud costs the issuer nothing and about a quarter of
the field pays a charge at price level, so charging on every line is free money and we are the only
team that does it on every line (219 charges against 121 to 179 for everyone else). It is also why our
headline fair rate (45%) is the lowest in the field and means nothing.

## 6. Coverage is the one binary that still costs real money

Coverage accuracy fell from 89% over games 40 to 54 to 77% over 55 to 75 (the case mix got harder:
57% of lines were payable against 72% before). It is worth 68,590 EUR of the window's 167,122 EUR of
avoidable cost: 29,326 in wrong accepts on 22 false positives, 39,264 in penalties on 29 false
negatives.

The four voices' coverage votes, against what the expert actually paid:

| voices calling it covered | items | truly covered | penalties | wrong accepts |
| --- | ---: | ---: | ---: | ---: |
| 4 of 4 | 107 | 83% | 50,649 | 73,881 |
| 3 of 4 | 7 | 86% | 3,056 | 190 |
| 2 of 4 | 4 | 25% | 82 | 0 |
| 1 of 4 | 23 | **70%** | 26,653 | 0 |
| 0 of 4 | 78 | 17% | 12,611 | 0 |

Two things are wrong with this. One voice for coverage means 70% covered and we treat it as 0.25,
below both the charge gate and the `2/3` limit threshold, so we charge 0.75x and set `b = 0`. And
unanimity is only 83% right, which is where all 73,881 of the wrong accepts sit.

Re-aggregating the votes settles at only +2,021 though, because on those lines our *median* is too low
as well: on the game-62 boiler we said uncovered and the expert paid 8,505, but our median was 3,500,
so even `b = median` would have rejected the fair charges. Both sides of that failure are one root
cause, and it is the estimate.

The unanimous coverage errors are episodic and case-level, not spread across items: games 63 (4 of 4
items wrong, 12,393), 67 (2 of 7, 12,184), 60 (3 of 4), 57 (5 of 11), and nothing at all in games 71
to 75. When the case is out of scope the voices miss it together. The boiler line is the clean
example: it recurs in games 28, 62 and 67 with a different truth every time, the expert paid 8,505 in
game 62 and nothing in game 67, and in game 67 all four voices said covered at 9,400, inside game 62's
proven bracket. Recall carries the price across claims correctly. Coverage does not carry, the prompt
block says so in as many words, and the voices still moved together.

## 7. What to ship, measured

Walk-forward through `c2f.backtest`, each game priced by a calibration and a field model fitted on the
other games, over all three windows:

| change | 55 to 75 | 40 to 54 | 20 to 39 |
| --- | ---: | ---: | ---: |
| **uncovered charge at 1.0x the median instead of 0.75x** | **+21,488** | **+3,617** | **+14,510** |
| cap `b` on goods lines at 1,000 | +46,778 | **-79,652** | +44,793 |
| cap `b` on goods lines at 2,000 | +27,626 | -69,054 | +21,397 |
| covered charge at 0.9x | -26,962 | | |
| covered charge at 1.1x | -13,961 | | |
| covered charge at 1.25x | -50,408 | | |
| any of the limit constants, any value | 0 | | |

1. **`UNCOVERED_CHARGE_MULT` 0.75 to 1.0.** One constant, +21,488 over the window (+1,023 a game) and
   positive in all three. The curve has a clean interior optimum: 0.5x is -39,164, 0.9x is +18,944,
   1.0x is +21,488, 1.25x is -4,700, 1.5x is -30,925. Item level it is 92 items up against 6 down, so
   it is a rule and not three items. It works because rejected fraud is free and our coverage call is
   wrong about a quarter of the time: the haircut only compounds the error when we are wrong and buys
   nothing when we are right.
2. **`COVERED_CHARGE_MULT` stays at 1.0, and the guard test that says otherwise is reading the old
   era.** `tests/test_backtest.py::test_no_charge_multiple_is_materially_better` currently fails on
   both constants over the full log: `UNCOVERED_CHARGE_MULT=1.0` gains 40,092 and
   `COVERED_CHARGE_MULT=0.95` gains 19,997. Split by era they separate cleanly:

   | constant | 55 to 75 | 40 to 54 | 20 to 39 | full log |
   | --- | ---: | ---: | ---: | ---: |
   | `UNCOVERED_CHARGE_MULT` 1.0 | +21,429 | +3,800 | +14,519 | +39,301 |
   | `COVERED_CHARGE_MULT` 0.95 | **-4,864** | +23,434 | +7,595 | +24,847 |

   The covered multiple's entire gain is games 40 to 54, the calibration-shift era, and it is
   negative in the window we are actually playing in. That is the same trap the charge level audit
   found at game 43, one era later: a sweep over a log that spans a pipeline change fits the era
   that is gone. Ship the first row, not the second.
3. **Do not ship the goods cap.** It is +47k here and -80k over games 40 to 54, and in this window
   three items carry it (a 5,500 ring limit against `t_lo = 2,421`, a 9,400 boiler against `t = 0`, a
   1,425 air conditioner against `t = 0`) against one that pays for it (3,912 of skilled worker hours,
   genuinely fair). It is a tail bet on the estimator being wrong upward on goods, not a rule.
4. **The remaining pot is the estimate on large replacement-goods lines**, 317k of income headroom on
   lines worth 600 or more. It is not reachable by any multiplier: a blanket 1.25x is -9,566 because it
   pushes the correctly priced service lines over `t`. It needs the estimate itself: what the expert
   pays to replace stolen jewellery, clothing, contents and electronics, which is the new-for-old
   replacement value and not a depreciated one.

## 8. The five learnings

1. **A calibration fitted on one prompt is a liability under the next one, and so is a sweep over a
   log that spans the change.** The shifts were removed at game 54 and the crossing rate halved, from
   39% to 20% to 13%. Everything good in this window traces back to that one constant. The same trap
   is live again in the opposite direction: the repo's own guard test reads the full log and asks for
   a 0.95x covered charge that loses money in the era we are playing in. Split every sweep by era
   before believing it.
2. **Fixing the compensating error exposes the error it compensated.** The shifts had been hiding an
   insurer-style haircut on replacement goods. It is now the single largest pot on the board.
3. **The insurer side is nearly a solved game and it was never the game.** Our limit is worth 1,857
   EUR against rejecting everything; field costs vary by 1.24x and field income by 4.1x. Spend the
   remaining hours on `a`, not on `b`.
4. **Coverage is one binary decision that four correlated voices get right 83% of the time when they
   agree, and it decides between `b = median` and `b = 0`.** It is episodic and case-level: when a case
   is out of scope all four voices miss it together. One voice for coverage against three is a 70%
   signal that we currently read as 25%.
5. **Charge on every line.** 15% of the window's income came from lines the expert valued at zero, and
   we are the only team that charges all of them.

## 9. What to try next, and what the measurement says about each

### The category that broke

Median `m / t_lo` on covered lines, by description category:

| category | games 55 to 75 | | games 1 to 54 | | forgone income 55 to 75 |
| --- | ---: | ---: | ---: | ---: | ---: |
| | n | `m / t_lo` | n | `m / t_lo` | |
| stolen / theft | 6 | **0.22** | 5 | 1.00 | 95,896 |
| replacement of goods | 14 | 0.73 | 29 | 0.92 | 85,297 |
| premium / upgrade wording | 5 | 0.71 | 12 | 0.94 | 30,170 |
| materials | 13 | 0.82 | 32 | 1.00 | 22,468 |
| disposal / removal | 8 | 0.87 | 27 | 0.96 | 21,382 |
| labour hours | 12 | 0.99 | 41 | 1.04 | 5,743 |
| drying / equipment rental | 9 | 1.00 | 53 | 1.08 | 5,345 |

The old problem categories (labour, drying equipment) are fixed. Theft and contents is the one that
broke, and it broke at game 54: the `wertsachen` calibration shift had been carrying it at 1.00 and it
fell to 0.22 the moment the shift went.

### It is a scope error, not a price error

The five worst lines are bundles priced as single articles:

| line | our median | `t_lo` |
| --- | ---: | ---: |
| g68p4 "Stolen jewellery, several unscheduled everyday pieces" | 190 | 2,234 |
| g68p1 "Replacement of stolen everyday clothing and personal effects (like-for-like)" | 275 | 1,555 |
| g66p1 "Replacement of stolen household contents (clothing, personal effects and everyday jewellery)" | 600 | 2,207 |
| g68p2 "Replacement of a winter coat worn twice before the theft" | 110 | 499 |
| g69p1 "Laptop replacement, equivalent to the damaged model" | 450 | 1,256 |

Every one carries `quantity = 1, pcs`, and the first three describe a category of contents rather than
an article. The voices price one coat, one ring, one bag of clothes. This is a prompt fix and a narrow
one: when a line names a bundle or a category of contents, price the whole bundle, and household
contents settle at new-for-old replacement cost, not a depreciated or second-hand value.

**A description-keyword multiplier is not the fix, and was measured.** Scaling every line matching
stolen or theft: +8,722 at 2x over games 55 to 75, but **-93,850 over games 40 to 54**, because the
same keywords catch the "Compensation for stolen X" template, which is a policy-schedule number and
which we already price well (game 44: we charged 9,361 against `t_lo = 8,942`, 557 against 544, 443
against 436). Narrowing to lines that say replacement and not compensation still gives +17,628 here
against -16,646 over games 40 to 54. The two families read alike and settle differently, so the
distinction has to be made by the voices, not by a regex over the invoice.

### The aggregator is symmetric and the payoff is not

Charging below `t` loses `n_opp * (t - a)` with certainty. Charging above `t` loses only the share of
the field that would not have paid, and about a quarter pays anyway. Upward errors are cheap, downward
errors are not, and the shipped aggregation is a log-median of four voices, three of which are Gemini
calls reading the same price table. On the under-priced lines those three cluster and the blind voice
carries the signal: 450/450/450 against 1,400 on the laptop, 275/275/275 against 1,200 on the
clothing, 400/400/400 against 1,125 on the skirting boards, 3,500/3,500/1,425 against 13,000 on the
game-62 boiler.

Taking the geometric mean of the Gemini median and the blind voice when the blind voice sits above
twice the Gemini median, settled with charge and limit both moved:

| window | lines it fires on | settled | without the top 3 | items up / down |
| --- | ---: | ---: | ---: | ---: |
| 55 to 75 | 17 | **+94,813** | +11,740 | 10 / 7 |
| 40 to 54 | 27 | +30,676 | -1,804 | 12 / 15 |
| 20 to 39 | 9 | +6,780 | -1,818 | 4 / 5 |

Positive in all three windows, a coin flip on item count, and carried by two or three items each time.
That is what an asymmetric payoff looks like and not, on its own, proof of a rule: the wins are the
boiler at +61,200 and the laminate at +15,447, the losses are bounded at -3,550. Worth running as an
experiment, not worth calling settled.

## 10. Caveats

- Three changes landed inside one hour and games 55 to 75 contain all of them. The recall split in
  section 3 is the only one identified separately, and only as a difference in differences.
- 21 games is 219 items and every sweep is checked for domination by naming the items that carry it.
  Rows without that check are marked as tail bets.
- `t_lo` is the highest fair charge anyone made and `t_hi` the lowest charge rejected as fraud. Items
  where our own charge is `t_lo` are excluded from the accuracy tables and kept in the money tables,
  where they are real income.
- Per-team nets in section 2 are standings deltas between the game 54 and game 75 records, which is
  settled money, not a model.
