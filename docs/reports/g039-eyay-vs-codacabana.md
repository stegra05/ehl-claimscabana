# eyay vs Codacabana

Written 2026-08-22, 23:45 local, after game 39 of 100. eyay leads the tournament at **+132,391** net;
we are rank 4 at **+2,496**. This report reconstructs every charge, verdict, acceptance and limit of
both teams from the public leaderboard transactions (`out/games.jsonl` for games 1 to 38, game 39
fetched with `c2f.review`), and settles what other charges would have earned against the real field.
Both teams' income, costs and accepted counts reconcile to the cent with the leaderboard's
`performance` counters, so every number below is the money that actually flowed.

## 1. The answer in short

- **The gap is income, not reviewing.** Over games 7 to 39 (eyay's active games) eyay out-earned us
  by 204k: **179k as issuer, 26k as reviewer**. Before game 7 we were 74k ahead because eyay had not
  submitted. The 26k on the reviewer side is entirely our game-27 valuables accept (46k relative);
  outside that game our limits beat eyay's by 20k.
- **The issuer gap sits in expensive lines.** 25 items carry 161k of the 179k. All of them are worth
  more than 600 EUR to the expert, and on almost all of them our estimate was 2 to 5x too low: the
  premium watch (t >= 7,225, we charged 1,261, eyay 3,482), the painting restoration (t >= 2,321, we
  764, eyay 2,225), linoleum removal per m2 (t 20.4/m2, we 6.7, eyay 19.6), laminate per m2 (t 77, we
  33, eyay 63), two air-conditioning units, and skilled-worker hours we had called uncovered.
- **eyay charges a constant fraction of the truth; we shrink towards a typical price.** Regressing
  log charge on log fair value: eyay's slope is 1.03 and their charge is 0.66 to 0.76 of `t` at every
  size. Our slope is 0.85: **1.30x the truth on a 50 EUR item, 0.65x on a 5,000 EUR item**. That is
  why we cross `t` on 39% of charges (eyay 17%) and still capture less where the money is: on items
  worth 600 EUR or more eyay collects 62 to 69% of the proven fair value, we collect 29 to 52%.
  Those items are 13% of the lines and 57% of eyay's income (42% of ours).
- **No multiplier on our charge recovers any of it.** Scaling every charge is flat between 0.85 and
  1.0 and loses 47k at 0.75 and 67k at 1.1 (games 7 to 39). Sending eyay's exact numbers on the same
  items would have earned us **+177k**; sending ours would have cost eyay 185k. The problem is
  per-item error on big lines plus coverage misses, not the level. The one bucket where a discount
  pays is hourly lines (0.8x: +11k to +14k, 11 to 18 items).
- **The acceptance rate (45.7% vs 35.3%) is a symptom of lower charges, not a source of income.** A
  fair charge pays 16a whether accepted or not. The only rows where acceptance is money are fraud
  charges: eyay 611 accepted rows, we 596. Two thirds of their extra acceptances are fair charges
  that cleared more reviewers' limits because they were lower; one third is 61 zero-charge items
  from games 1 to 6 that they did not play.
- **Most of the leaderboard gap is historical.** Games 10, 11, 12, 17 (old estimator, the watch, the
  missed submission) are 154k relative, game 27 is 46k. Since game 18, excluding game 27, eyay made
  +84,850 and we made +77,260. In games 34 to 39 we are 33k ahead. The structural pattern is still
  there in the current pipeline (slope 0.91, fair share 44% vs eyay's 64% in games 34 to 39), and it
  is what limits the upside on the lines that matter.

## 2. Scoreboard after game 39 (leaderboard counters)

| | eyay | Codacabana |
| --- | ---: | ---: |
| net | +132,391 | +2,496 |
| income | 988,375 | 880,120 |
| costs | 855,983 | 877,624 |
| rank | 1 of 17 | 4 of 17 |
| issued charges accepted | 3,283 of 7,184 (45.7%) | 2,539 of 7,184 (35.3%) |
| reviewed charges accepted | 2,895 (40.3%) | 3,982 (55.4%) |
| accepted wrongly (paid a fraud charge) | 170 | 316 |
| wrongful rejections (1.5a penalty) | 1,994 | 1,102 |
| correct rejections | 2,295 | 2,100 |

Acceptance rate decomposed (449 items x 16 reviewers):

| accepted rows | eyay | Codacabana |
| --- | ---: | ---: |
| zero-charge items (16 each) | 1,088 (68 items, 61 of them games 1 to 6) | 880 (55 items) |
| fair charges | 1,584 (7.5 of 16 reviewers on 210 items) | 1,063 (6.1 of 16 on 174 items) |
| fraud charges | 611 (3.6 of 16 on 171 items) | 596 (2.7 of 16 on 220 items) |
| total | 3,283 = 45.7% | 2,539 = 35.3% |

Fair rows pay the same whether accepted or rejected (the rejecting reviewer pays 0.5a more to the
lawyer, we still get a). Fraud rows are the only acceptances that are income, and there the two
teams are level. Higher acceptance comes from charging less, which is not a goal in itself.

## 3. Timeline: when the gap opened

Per-block income and cost from the transactions (eyay did not submit in games 1 to 6 and 39):

| games | items | eyay income | eyay cost | eyay net | our income | our cost | our net | eyay cum. | our cum. |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 to 6 | 61 | 0 | 38,649 | -38,649 | 70,308 | 34,426 | +35,881 | -38,649 | +35,881 |
| 7 to 9 | 61 | 121,815 | 81,492 | +40,322 | 110,227 | 72,790 | +37,437 | +1,674 | +73,318 |
| 10 to 17 | 121 | 296,726 | 265,351 | +31,375 | 167,693 | 284,219 | -116,526 | +33,048 | -43,208 |
| 18 to 25 | 61 | 277,359 | 208,730 | +68,629 | 226,300 | 179,389 | +46,911 | +101,677 | +3,704 |
| 26 to 33 | 66 | 136,313 | 92,579 | +43,734 | 130,709 | 152,232 | -21,522 | +145,411 | -17,819 |
| 34 to 39 | 79 | 156,162 | 169,181 | -13,020 | 174,882 | 154,568 | +20,315 | +132,391 | +2,496 |

Five games explain 200k of the 204k relative loss since game 7: game 10 (the watch, +39.5k for
eyay), game 11 (our missed submission, +41.0k), game 12 (painting and craftsman lines, +38.9k),
game 17 (floor removal and drying, +35.0k) and game 27 (the 65k valuables limit, +46.1k). eyay was
ahead in 21 of the 33 games, with a median per-game net of 3.5k against our 2.0k.

## 4. Issuer: where the 179k comes from (games 7 to 39, 388 items)

### 4.1 Verdict mix

| | eyay | Codacabana |
| --- | ---: | ---: |
| charged 0 | 7 | 26 (15 of them game 11) |
| fair (a <= t) | 210 | 154 |
| fraud on an item the field proved covered | 56 | 97 |
| fraud on an item nobody was ever paid for (t = 0 bet) | 115 | 111 |
| fair share of charges | 55% | 43% |
| fair income (16a) | 755,030 | 601,596 |
| fraud income (a x acceptors) | 233,345 | 208,216 |
| reviewers paying a fair charge / a fraud charge | 7.5 / 3.6 | 6.4 / 2.7 |

### 4.2 Income difference by item class

| eyay verdict | our verdict | items | eyay income | our income | difference |
| --- | --- | ---: | ---: | ---: | ---: |
| fair | fair | 134 | 608,799 | 523,175 | +85,624 |
| fair | fraud | 61 | 111,700 | 32,734 | +78,965 |
| fair | zero | 15 | 34,532 | 0 | +34,532 (game 11) |
| fraud | fair | 18 | 43,101 | 65,252 | -22,152 |
| fraud | fraud | 142 | 186,113 | 172,118 | +13,995 |
| zero | fair | 2 | 0 | 13,169 | -13,169 (game 39) |
| other | | 16 | 4,131 | 3,363 | +768 |
| total | | 388 | 988,375 | 809,812 | **+178,563** |

On the 134 items where both charges were fair, eyay's charge is lower than ours on 82 and higher on
52 (geometric mean ratio 0.85), yet eyay earns 86k more there: the items where they are higher are
the expensive ones.

### 4.3 The items that carry the gap

25 items with a difference of 5,000 EUR or more sum to +160,787; the other 363 items sum to
+17,776. The largest:

| game/pos | item | eyay a | our a | proven t | our median | difference |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 10/3 | Compensation for stolen watch (premium) | 3,482 fair | 1,261 fair | >= 7,225 | 1,392 | +35,548 |
| 12/12 | Full restoration of the painting | 2,225 fair | 764 fair | >= 2,321 | 715 | +23,369 |
| 17/8 | Linoleum floor removal, 82.8 m2 | 1,625 fair | 556 fair | >= 1,690 | 745 | +17,102 |
| 25/13 | Skilled worker hours, 14 h | 1,097 fair | 175 (p_cov 0) | >= 1,097 | 980 | +14,754 |
| 19/4 | Reinstate flooring, walls, skirting | 3,132 fraud, 8 paid | 854 fair | [854, 1,242) | 894 | +11,388 |
| 24/4 | Restore plasterboard ceilings | unpaid fraud | 708 fair | >= 1,024 | 800 | -11,327 |
| 17/16 | Large-area drying, 121.9 m2 | 2,732 fraud, 4 paid | 4,267 fraud, 0 paid | [2,600, 2,732) | 5,486 | +10,929 |
| 11/21 | (no submission) | 681 fair | 0 | >= 986 | | +10,891 |
| 20/1 | Air conditioning unit, living room | 1,783 fair | 1,118 fair | >= 2,345 | 1,425 | +10,640 |
| 24/3 | Reinstate parquet and skirting | unpaid fraud | 884 fraud, 11 paid | [240, 884) | 1,100 | -9,725 |
| 39/2 | Moisture measurement and drying | 0 (no submission) | 555 fair | [555, 710) | 555 | -8,877 |
| 7/1 | Air conditioning unit, living room | 1,233 fair | 683 fair | >= 1,233 | 899 | +8,787 |
| 18/7 | Supply and install laminate, 18 m2 | 1,126 fair | 587 fair | >= 1,380 | 761 | +8,630 |
| 35/15 | Skilled worker hours, 10.5 h | 629 fair | 845 fraud | [629, 709) | 845 | +7,535 |

### 4.4 Charge level by the size of the true value

`t_mid` is the geometric middle of the bracket the *other* teams proved (1.27 x the lower bound when
nobody charged above it). "Captured" is income divided by what charging exactly the proven fair value
on every item would have earned.

| true value | team | items | a / t_mid (geo. mean) | p25 | p50 | p75 | fair | fraud | income | captured |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| under 60 | eyay | 31 | 0.71 | 0.40 | 0.66 | 1.15 | 20 | 11 | 9,629 | 62% |
| | us | 31 | 1.39 | 0.87 | 1.47 | 2.24 | 9 | 17 | 6,161 | 40% |
| 60 to 200 | eyay | 109 | 0.54 | 0.35 | 0.50 | 0.93 | 85 | 24 | 103,195 | 64% |
| | us | 109 | 1.04 | 0.65 | 0.94 | 1.71 | 55 | 48 | 100,732 | 63% |
| 200 to 600 | eyay | 77 | 0.57 | 0.37 | 0.61 | 0.87 | 63 | 12 | 235,949 | 57% |
| | us | 81 | 0.72 | 0.53 | 0.79 | 1.02 | 55 | 21 | 279,038 | 63% |
| 600 to 1,500 | eyay | 44 | 0.51 | 0.45 | 0.58 | 0.75 | 37 | 6 | 343,625 | 69% |
| | us | 39 | 0.53 | 0.30 | 0.60 | 0.82 | 29 | 8 | 239,771 | 52% |
| 1,500 and up | eyay | 8 | 0.83 | 0.63 | 0.76 | 1.03 | 5 | 3 | 217,033 | 62% |
| | us | 8 | 0.54 | 0.26 | 0.36 | 1.16 | 5 | 3 | 102,631 | 29% |

Below 200 EUR we are level in money despite crossing `t` on half the items (the items are small).
Between 200 and 600 we are ahead by 43k: our 0.72 to 0.79 of `t` beats eyay's 0.57. Above 600 eyay
is ahead by 218k: our charge sits at a quarter to a third of the truth on a quarter of those items.

The same table for the current pipeline (games 18 to 39): under 200, both 62% captured; 200 to 600,
us 73% vs eyay 57% (+53k for us); 600 and up, eyay 73% vs us 56% (+98k for eyay). Games 34 to 39
alone: 600 and up, eyay 64% vs us 57%.

### 4.5 Level against the truth: slope, dispersion, rank in the field

Regression of log charge on log `t_mid`, items where the others proved both bounds:

| | items | slope | a / t at 50 EUR | at 500 EUR | at 5,000 EUR | residual std |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| eyay | 172 | 1.03 | 0.66 | 0.71 | 0.76 | 0.83 |
| Codacabana | 151 | 0.85 | 1.30 | 0.92 | 0.65 | 0.66 |
| our calibrated median | 151 | 0.92 | 1.13 | 0.93 | 0.77 | |
| field median charge | 179 | 0.94 | 0.93 | 0.82 | 0.72 | |

eyay's charges are *not* more precise than ours (residual 0.83 vs 0.66); they are lower, by a
constant factor, at every size. Ours are shrunk towards a typical price: the charge rule adds to the
median's shrinkage (0.92 to 0.85) through the 0.75x below the coverage gate on lines that turn out
covered. In log(a / t_mid): eyay mean -0.38, we +0.08; 39% of our charges sit more than 30% above
`t_mid` (eyay 17%); 32% of eyay's sit more than 50% below it (we 12%).

Rank of the charge among the field's charges on the same item (games 10 to 39, 0 = lowest): eyay
median 0.42, highest in the field on 4% of items, above 80% of the field on 12%. Codacabana median
0.71, **highest in the field on 28% of items**, above 80% of the field on 43%. On a typical item 92%
of the field's charges are fair, so the highest charge on an item is nearly always the one that
crosses `t`.

### 4.6 Coverage calls

| | eyay | Codacabana |
| --- | ---: | ---: |
| items the others proved covered | 269 | 268 |
| charged 0 on them (forgone, at least) | 3 (20k) | 18 (60k, 15 from game 11) |
| fair on them | 210 | 153 |
| crossed `t` on them | 56 | 97 |
| items nobody was paid for: charged / income | 105 / 78,942 | 112 / 81,480 |

We believed 41 of the 268 proven-covered items were uncovered (`p_covered` < 0.5). eyay earned
97,618 on those 41, we earned 68,732 (the 0.75x bet below the gate recovers part of it); charging
the proven value would have earned 61k more. The costliest were labour lines the assessment read as
unrelated work: skilled-worker hours in games 25 and 37 (t >= 1,097 and >= 1,009).

### 4.7 The t = 0 bets

On items nobody was ever paid for, the two strategies earn the same: eyay charges a median of 68 EUR
(0.95x the field median), 3.0 reviewers pay, 752 EUR per charge; we charge a median of 130 EUR
(1.11x the field median), 2.5 reviewers pay, 727 EUR per charge. Field-wide, the share of reviewers
that pays a fraud charge falls with its level: 36% below 0.5x the field median, 25% at 0.8 to 1.2x
(the highest income per charge, 1,940 EUR), 15% at 1.2 to 2x, 7% at 2 to 4x. Our bets are already
at the productive level.

## 5. Different a's: what the settlement says

Method. For a candidate charge a' on an item, P(fair) comes from the bracket the other teams
proved (log-linear inside it, closed at 1.61x the lower bound when open, as in `c2f/backtest.py`).
The number of reviewers who would pay a fraud charge comes from each reviewer's own limit bracket on
that item, reconstructed from its accept and reject decisions on every charge it saw (the highest
charge it accepted, the lowest it rejected), so the settlement uses the real opponents' real limits
instead of the fitted `r(a)`. Settling the charges we actually sent reproduces our income within 2%
and eyay's within 3.5%. Deltas are the point; euros are approximate.

Every charge scaled by k (limits unchanged):

| k | games 7 to 39 | games 18 to 39 |
| ---: | ---: | ---: |
| 0.60 | -103,991 | -94,889 |
| 0.75 | -47,206 | -25,778 |
| 0.85 | -6,354 | -2,117 |
| 0.90 | -1,262 | -1,013 |
| 1.00 | 0 | 0 |
| 1.10 | -67,499 | -55,867 |
| 1.20 | -86,287 | -66,626 |

Scaling only one side of the coverage gate (games 7 to 39): covered items at 0.9x -1.5k, at 0.75x
-41k, at 1.2x -75k; uncovered items at 0.9x +0.2k, at 0.75x -5.7k, at 1.2x -11k. Both multiples are
at their optimum, as `c2f/backtest.py` found.

Cross-over on the 342 items both teams charged: our charges settle at 777k, eyay's at 985k. **We
charging eyay's numbers: 954k (+177k). eyay charging ours: 800k (-185k).** The entire gap is in
which number is sent per item.

Best multiple of our calibrated median per item, with hindsight (covered calls, games 10 to 39): p10
0.50, p25 0.75, median 1.05, p75 1.55, p90 2.00. The aggregate optimum is 0.95 (+1.9k over 1.00). A
multiplier cannot serve items that need 0.5 and items that need 2.0 at the same time.

Multiple by bucket, covered items, settled change against 1.0x:

| bucket | items (10 to 39) | 0.7x | 0.8x | 0.9x | 1.1x | items (18 to 39) | 0.8x | 0.9x |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| hourly lines | 18 | +8,489 | **+14,375** | +8,121 | -12,844 | 11 | **+11,339** | +4,799 |
| pieces (stk) | 116 | -47,871 | -27,538 | -8,887 | -23,026 | 92 | -17,194 | -3,810 |
| m2 | 13 | +3,379 | +5,801 | +3,626 | +2,439 | 7 | +4,774 | +2,952 |
| flat rates | 39 | -22,385 | -11,540 | -6,106 | -12,928 | 28 | -7,750 | -4,300 |
| services | 140 | -36,991 | -5,741 | +3,345 | -21,123 | 104 | -1,666 | +3,234 |
| goods | 56 | -20,206 | -13,991 | -7,010 | -25,136 | 40 | -8,144 | -4,109 |
| our median >= 600 | 32 | -23,164 | -5,074 | -2,267 | -34,386 | 27 | -367 | -74 |

Hourly lines are the one bucket where charging below the median pays, and it is what theory says for
a well-estimated line: at the 0.2 spread the calibration measures for hourly lines, the Myerson
optimum is 0.78x the median with a 10% chance of crossing `t`, while charging the median crosses it
half the time. Games 34 and 35 show it: technician hours 656 against t in [629, 656), skilled hours
845 against [629, 709), helper hours 238 against [229, 238). Everything else loses at any other
multiple, and the items above 600 EUR sit on a cliff at 1.1x: the ones we have right are at `t`.

## 6. Reviewer: not where the gap is (games 7 to 39)

| | eyay | Codacabana |
| --- | ---: | ---: |
| fair charges accepted (cost) | 569 (137,423) | 1,438 (246,983) |
| fair charges rejected, 1.5a paid (of which avoidable 0.5a) | 1,863 (618,066; 206,022) | 1,050 (468,110; 156,037) |
| fraud charges accepted (cost) | 170 (61,846) | 275 (128,104) |
| fraud charges rejected | 2,036 | 1,894 |
| total cost | 817,334 | 843,198 |

eyay's limits, reconstructed from their decisions: the limit sits below their own charge on 258 of
283 items (median 0.73x their charge, 0.70x the field median charge), and below the proven fair
value on 231 of 269 covered items (ours: 148 of 251). They reject 60% of everything and pay 206k of
avoidable lawyer fees; in exchange they almost never pay a large fraud charge.

Cross-over and baselines, our incoming charges: our actual limits 843,198; eyay's limits 832,461
(the 11k saving is game 27); reject everything 838,585. eyay's incoming charges: their limits
817,334; our limits 869,271 (+52k); reject everything 824,200. So eyay's reviewing beats reject-all
by 6.9k in total, ours loses 4.6k to reject-all in total and beats it by 39.8k outside game 27. Our
rule is the better one; the tail exposure that the 3,000 EUR cap (decision 54) closed after game 31
was the whole difference. The largest single losses of both teams are the same items (the watch in
game 10 rejected by both, 48.6k and 58.6k; the drying line in game 17; the laminate in game 18), which
is the estimator again, not the limit rule.

## 7. Why our estimates miss: our own voices

From `out/runs.jsonl`, raw voice medians and the calibrated result:

- **Betterment and like-for-like haircuts on replacement goods.** Watch, game 10: voices 1,500 /
  1,200 / 1,500 "indemnified only up to the value of the pre-loss standard model", calibrated to
  1,072; the expert paid at least 7,225. Air conditioning unit, game 20: 1,250 / 1,425 / 1,425 /
  1,425 "covered like-for-like price only"; t >= 2,345. Game 7 unit: 683 charged, t >= 1,233.
  Decision 32 fixed valuables after game 10; replacement goods still get the haircut.
- **Price-table anchors on m2 lines.** Linoleum removal, game 17: all three voices 745 (82.8 m2 x
  the table's 9 EUR); t 20.4 EUR/m2. Large-area drying, game 17: all three 5,486 (121.9 x 45);
  t under 22.4/m2. Laminate, game 18: 756 / 810 / 720 (42/m2); t 77/m2. Three voices with the same
  table row agree on the same wrong number, and the log-median cannot outvote them.
- **Small parts priced 3 to 4x above market by the Gemini voices, right by Luna.** Four Profipress
  elbows, game 34: 80 / 88 / 94 / 16 (Luna), calibrated 111, t in [39, 43). Three transition pieces,
  game 35: 202 / 202 / 202 / 25, charged 268, t in [68, 157). Rock wool sections: 171 / 165 / 171 /
  78, charged 222, t in [68, 222). The `sanitaer/stk` calibration shift is -0.135 against residuals
  of -0.6 to -1.0 on these lines. Income at stake is small (section 4.4), but every crossing also
  sets `b = a` through the clamp and buys a wrong accept.
- **Relatedness read as exclusion on labour lines.** Skilled worker hours, game 25: three voices
  p = 0 "plaster removal in the attic is unrelated to the basement leak"; charged 175 under the gate;
  t >= 1,097, eyay charged exactly that.
- **Hourly rates slightly high, then charged at the median.** Section 5.

## 8. What the data supports

1. **Price the expensive lines properly; that is where the money is.** Lines worth 600 EUR or more are
   13% of items and 57% of eyay's income. The two failure modes are known and specific: no betterment
   or like-for-like haircut on replacement goods (the expert pays the replacement value the documents
   imply), and m2 rates from the table that are a third of market. A dedicated pass on the two or
   three highest-value lines of a case, in parallel with the main voices and therefore free on the
   clock, with quantity x unit rate spelled out and the haircut rule removed, targets exactly the
   items in section 4.3. Measure it with `c2f.backtest` before shipping.
2. **Charge hourly lines at 0.8x the median.** +11k to +14k settled on 11 to 18 items, consistent
   with the Myerson optimum at the measured 0.2 spread. Small sample; the theory is what makes it
   credible. The other buckets stay at 1.0x.
3. **Stop turning relatedness doubt into a 0.75x bet on labour lines.** 41 proven-covered items were
   believed uncovered; eyay earned 98k on them, we 69k. The prompt's "unrelated work" rule fires on
   lines the expert pays when they sit on the repair path.
4. **Small goods: let Luna win or calibrate harder.** The three Gemini voices are correlated on
   small parts; the four-voice log-median sides with them. Either weight the blind voice on goods
   with small quantities or let the `sanitaer/stk` shift move to what the residuals say.
5. **Do not copy eyay's level.** 0.75x on everything loses 47k (7 to 39) and 26k (18 to 39). Their
   edge is never charging 0 on a covered line (3 of 269 against our 18) and being right on the
   expensive ones, not the discount.
6. **Do not copy eyay's limits.** They beat reject-all by 7k; ours beat theirs by 20k outside game
   27, and the 3,000 EUR cap already closed that tail.
7. **Never miss a submission.** Game 11 alone is 41k of the 204k. The provisional submission since
   game 17 covers this; keep it.

## 9. Method and caveats

- Verdicts: a charge rejected and still paid is fair, rejected and unpaid is fraud (every charge is
  rejected by at least one team). `t` is known only as a bracket: highest fair charge, lowest fraud
  charge. Brackets used against a team come from the other teams only.
- eyay's charge is invisible on 13 fraud items nobody paid; their limit is known only as a bracket
  between the highest charge they accepted and the lowest they rejected. Where the report needs one
  number it uses the lower end (which reproduces their actual decisions exactly).
- The settlement harness (section 5) credits fraud income from the reconstructed reviewer brackets,
  interpolating where a reviewer's bracket is open; it ignores the payment cap except the 2,000 EUR
  floor observed on t = 0 items (games 28 and 29). It reproduces actual income within 2 to 3.5%.
- Our recorded limit for game 29 differs from the decisions that settled (18k); cost tables use the
  actual decisions.
- All figures games 7 to 39 unless stated. Inputs: `out/games.jsonl`, `out/runs.jsonl`, the public
  leaderboard API. Analysis scripts live in the session scratchpad and are not part of the repo.
