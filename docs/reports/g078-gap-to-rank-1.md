# The gap to rank 1, and where the remaining leverage is

Written 2026-08-23 after game 78 of 100. **We are rank 3 at +196,025.** error404 ai leads at
+325,974, eyay is second at +287,300. Companion to `docs/reports/g075-post-game-54-review.md`, which measures what the
game-54 change did. This one asks a different question: what separates us from the two teams above
us, and what is worth doing in the 22 games that are left.

Data: `out/games.jsonl` joined with `out/runs.jsonl`, games 54 to 78. Every counterfactual is settled
against the real field: the bracket for `t` comes from the other teams' charges only, and the number
of reviewers who pay a fraud charge comes from each reviewer's own limit bracket, reconstructed from
its accept and reject decisions on that item. The harness reproduces our actual income within 1.8%
and error404's within 5.8%. Where a result depends on fraud income it is also shown with fraud income
set to zero (`fw0`), which is the pessimistic reading. Scripts in the session scratchpad.

## 1. The answer in short

- **Since game 54 we are the second-strongest team in the field and eyay has stopped scoring.**
  Over games 54 to 78: error404 +219,383, us +155,599, Teamers +133,845, Bin busy +122,004, eyay
  +21,683. eyay's entire lead is historical. At the current per-game rates we pass them around game
  96 with no changes at all.
- **Against error404 the gap is five items.** Their income over the 25 games is 92,648 higher than
  ours; their costs are 28,864 higher, so on net they are 63,784 ahead. Of the 92,648 income gap,
  **80,075 is one line** (game 62 position 1, the boiler renewal). Take out the five worst items and
  we are **40,746 ahead of them** across the other 280.
- **There is no structural difference left.** Regressing log charge on log fair value over games 54
  to 78: our slope 0.78 against their 0.77, our charge 0.54 of `t` at 1,000 EUR against their 0.59,
  residual spread 0.57 against their 0.60. We are marginally *more* precise and we pay less as a
  reviewer. The old eyay-report picture of a shrinking estimator against a constant-fraction one is
  gone.
- **The whole tournament sits in the biggest lines of each case.** The ten largest items by proven
  `t` over 25 games carry 32% of our income and 42% of theirs, and the gap on those ten alone is
  117,884, more than the total gap. The other 275 items are a wash.
- **The mechanism behind the misses is the aggregator, not the level.** On the lines we lose, three
  Gemini voices cluster low and Luna is high and right. A median of four with three correlated
  voices discards the fourth by construction. Game 68 position 1: voices 275 / 275 / 275 / 1,200,
  we charged 275, the expert paid at least 1,555.
- **Every flat multiplier still loses.** 1.25x the median settles -42,735 over games 54 to 75 and
  1.5x settles -133,928. This is the same finding as `docs/reports/g043-charge-level-audit.md` and it has not
  changed. Only a rule that fires *selectively on disagreement* gains.

## 2. Standings and per-game rates

| | error404 ai | eyay | Codacabana |
| --- | ---: | ---: | ---: |
| net after game 78 | +325,974 | +287,300 | +196,025 |
| net, games 54 to 78 | +219,383 | +21,683 | +155,599 |
| per game since 54 | +8,414 | +195 | +5,882 |
| projected at game 100 | +511,078 | +291,591 | +325,437 |

Rank 2 is on track without any change. Rank 1 needs about **+8,400 per game more than we make now**,
which no incremental rule reaches. It is reachable only through the big lines, and the size of the
prize is right: a single item has been worth 136,075 in this window.

## 3. Issuer income by the size of the truth (games 54 to 75, covered items)

`captured` is income divided by what charging exactly the proven fair value would have earned.

| true value | team | items | a / t (geo) | fair | fraud | income | captured |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| under 60 | us | 19 | 1.15 | 10 | 9 | 8,266 | 68% |
| | error404 | 21 | 1.31 | 9 | 12 | 7,920 | 58% |
| 60 to 200 | us | 37 | 0.80 | 29 | 8 | 45,785 | 68% |
| | error404 | 38 | 1.02 | 22 | 13 | 36,527 | 50% |
| 200 to 600 | us | 32 | 0.77 | 23 | 9 | 100,680 | 54% |
| | error404 | 29 | 0.78 | 23 | 5 | 106,291 | 63% |
| 600 to 1,500 | us | 29 | 0.52 | 27 | 2 | 218,366 | 53% |
| | error404 | 30 | 0.49 | 28 | 2 | 207,153 | 48% |
| **1,500 and up** | **us** | **12** | **0.45** | 11 | 1 | **264,561** | **46%** |
| | **error404** | **12** | **0.65** | 11 | 1 | **385,132** | **67%** |

Four of the five bands are ours. The 1,500-and-up band is 12 items and **-120,571**.

The items that carry it, with the raw voice medians from `out/runs.jsonl`:

| game/pos | line | our a | proven t | voices (3x gemini, luna) |
| --- | --- | ---: | ---: | --- |
| 62/1 | Renew boiler system incl. flue and tank | 3,500 | >= 8,505 | 1,425 / 3,500 / 3,500 / **13,000** |
| 66/1 | Replacement of stolen household contents | 600 | >= 2,207 | 450 / 600 / 600 / **1,000** |
| 68/1 | Replacement of stolen everyday clothing | 275 | >= 1,555 | 275 / 275 / 275 / **1,200** |
| 68/4 | Stolen jewellery, unscheduled everyday | 190 | >= 2,234 | 120 / 190 / 190 / **600** |
| 69/1 | Laptop replacement, repair uneconomic | 450 | t in [1,256, 1,330] | 450 / 450 / 450 / **1,400** |
| 71/9 | Disposal of green waste, 15 m3 | 60 | t in [573, 662] | 60 / **450** / 55 / 0 |

Two failure modes, both visible in the voice strings. Replacement goods get a like-for-like or
betterment haircut from the Gemini voices while the expert pays the replacement value. And on game
62 the three Gemini voices read the case as excluded (`p=0.00`) while Luna read it as covered at
13,000; the expert paid at least 8,505.

## 4. What the reviewer side says: nothing

Costs over games 54 to 75, settled against our real incoming charges:

| limit rule | cost | vs what we actually paid |
| --- | ---: | ---: |
| **what we submitted** | **557,577** | 0 |
| our rule replayed at today's constants | 564,292 | +6,715 |
| reject everything (`b = 0`) | 575,216 | +17,639 |
| best constant `b` (1,500) | 604,087 | +46,510 |
| accept everything | 691,906 | +134,328 |

Our limit is the best rule tested, it beats reject-all by 17,639, and error404 pays 28,864 *more*
than we do over games 54 to 78. There is nothing here. Do not spend the remaining hours on `b`.

## 5. The one measured change: escalate on voice disagreement

`aggregate()` in `c2f/assess.py` takes the median of four log medians. With three correlated Gemini
voices and one blind Luna call, the median of four is the geometric mean of the two middle Gemini
values, so **Luna cannot move the estimate up, ever**. It can only move it down, by displacing a
Gemini value into the middle pair.

Candidate rule: when the highest voice median is at least `k` times the lowest, use the geometric
mean of the **two highest** instead of the median of all four. Otherwise nothing changes. Settled
income against the shipped aggregator, over four disjoint windows:

| rule | 20-39 | 40-53 | 54-65 | 66-78 | sum | sum, no fraud income | per game (pess.) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| escalate above 2.0x | +11,995 | +30,796 | +59,451 | +22,325 | +124,567 | +82,728 | +1,402 |
| escalate above 2.5x | +10,426 | +22,692 | +58,332 | +19,560 | +111,010 | +83,176 | +1,410 |
| **escalate above 3.0x** | **+12,258** | **+25,395** | **+43,572** | **+18,413** | **+99,638** | **+78,270** | **+1,327** |

Positive in every window and, at 2.5x and 3.0x, in every window with fraud income zeroed as well.
It fires on 33 of 263 items (13%) and lifts the estimate by a median factor of 1.41. The 3.0x
threshold is the safest and 2.0x the largest; the plateau between them is flat.

For comparison, what does not work: `max` of the four voices (+53,728 with fraud income, only
+17,913 without), Luna alone (-42,323), the Gemini median alone (-6,958), a flat 1.25x (-42,735), a
flat 1.5x (-133,928), and a hard price floor from `c2f/recall`'s proven earlier verdicts (-3,660;
recall is already in the prompt and the floor only fires where the voices were already above it).

## 6. Two smaller levers, with their risk stated

**`UNCOVERED_CHARGE_MULT` 0.75 to 1.0.** Sum +18,422 over the four windows, +7,706 with fraud income
zeroed, but **-19,398 on games 40 to 53**. `docs/reports/g075-post-game-54-review.md` measures +21,488 on games 55 to
75 with `c2f.backtest`. One constant, and it stacks with section 5 (+155,256 / +101,862 combined at
the 2.0x threshold). The 40-to-53 window is the reason to treat it as second in line, not first.

**Coverage from the highest voice instead of the mean.** When the four voices split on coverage (35
of 230 items in games 54 to 75) the field proved the item covered on 24 of them, 69%. Taking the
maximum `p_covered` instead of the mean adds +25,936 on games 66 to 78 on top of section 5, and
+82,875 on games 54 to 65, but costs **-19,050 on games 40 to 53**. Gating it to items above 1,000
EUR does not remove the 40-to-53 loss. High variance, prompt-dependent, and the coverage gate only
moves the charge between 0.75x and 1.0x of the same median, so it cannot fix a median that is 2.4x
too low. Lower priority than it first looks.

## 7. What this means for the last 22 games

1. **Protect rank 2.** It arrives on its own. Nothing with a measured negative window should ship.
2. **Ship the disagreement escalation.** Roughly ten lines in `aggregate()`, +1,300 to +2,100 per
   game, positive in every window tested. This is the only free money left in the pricing layer.
3. **Everything else goes into the two or three most expensive lines of each case.** They are 40% of
   the income, the whole gap to rank 1, and the only place where a single decision is worth 100k. A
   dedicated pass on those lines, running in parallel with the main voices and therefore free on the
   60-second clock, with quantity times unit rate spelled out and the like-for-like haircut removed,
   targets exactly the six items in section 3. This was already recommendation 1 of
   `docs/reports/g039-eyay-vs-codacabana.md` and it has never been built.
4. **Do not touch the limit rule, the charge multiples, or the calibration.** All three are measured
   flat or negative, in this report and in the two before it.
