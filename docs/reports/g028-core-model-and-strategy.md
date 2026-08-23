# Core model and strategy run report

Date: 2026-08-22
Scope: live games 1 to 28 and the changes that affected them
Team: Claimscabana

## Executive summary

Claimscabana finished game 28 at cumulative net **-19,765.73 EUR** and rank 6. Games 20 to 28
recovered **20,237.88 EUR**, but the batch was volatile: game 24 made 40,917.41 EUR, game 27
lost 31,556.81 EUR, and game 28 recovered 5,524.58 EUR. Games 1 to 9 had previously built
73,318.45 EUR before the large losses described below.

The central finding is that there was no single "model quality" problem:

1. **Valuation error was the largest strategic problem.** The estimated fair-value median
   was often wrong by factors of 2 to 5, in both directions. The limit policy could not
   rescue that. It rejected fair incoming charges when the median was low and accepted
   fraud when the median was high.
2. **Coverage errors were systematic, not random.** Three calls to the same model and
   prompt reduced variance but repeated the same interpretation errors. Examples include
   game 5 ancillary work that the expert paid, game 7 the unaffected kitchen air
   conditioner, and game 15 multiple covered lines classified at zero.
3. **The original reviewer model was structurally wrong.** It treated an opponent's charge
   as a Gaussian signal of true value and fitted only censored paid transactions. This
   pushed limits too high on overvalued items. The replacement after game 8 was more
   defensible, but later `b >= a` and spread-cap heuristics again coupled the independent
   issuer and reviewer decisions.
4. **One operational failure was as expensive as a major model failure.** Game 11 made no
   submission because the invoice legitimately skipped position 12 and strict validation
   rejected all three assessments. That round alone lost 36,016.63 EUR.
5. **The recorded deployment story initially differed from the documented story.** Games 18
   and 19 did not use Luna, range-only prices, or four-voice median aggregation. The new
   strategy first affected game 20 and then ran successfully through game 28. Game 24
   completed with only three voices after one Gemini response dropped.
6. **The newest large regression was reviewer exposure on valuables.** Game 27 assigned
   full coverage to an uncovered robbery compensation line and set `b = 65,051.60` through
   the four-times-median valuables rule. Wrong accepts cost 48,274.57 EUR. In game 28 all
   ten flood lines were correctly classified as uncovered, zero limits cost nothing, and
   capped fraud payments generated 5,524.58 EUR.
7. **Reject-all is a benchmark, not the next production policy.** On games 20 to 28,
   `b = 0` looks 29,936.91 EUR better only because it avoids game 27's 48,274.57 EUR
   outlier. Excluding game 27, reject-all is 14,521.54 EUR worse because fair-item rejection
   fees dominate. The corrective target is extreme limits, not all positive limits.

The strongest improvements were deterministic parsing, post-game settlement reconstruction,
the diversified four-voice assessment, charging uncovered items, the position-gap fix, and
provisional submission. The clearest harmful changes were the game-8 fitted fraud mixture,
the original censored opponent model for `b`, coupling `b` to own charge, and the special
four-times-median valuables limit.

## Evidence and method

This report uses these sources, in descending order of authority:

- `out/runs.jsonl`: live run time, actual model returned by each call, raw and calibrated
  estimates, submitted `a` and `b`, API response, and failures.
- `out/games.jsonl`: per-item reconstructed verdict, threshold bounds, incoming charges,
  accept decisions, penalty cost, and wrong-accept cost.
- `data/runs.jsonl` and `data/games.jsonl`: committed snapshots that stop after game 19.
- Git history across all refs: commit author time and exact code diff.
- `docs/evaluation.md`, `docs/bench.md`, and `docs/decisions.md`: contemporaneous intent,
  counterfactuals, and explanations. These are treated as claims when they conflict with
  run records.
- `docs/challenge.md`, `docs/math.md`, and `GAME_DESCRIPTION.md`: payoff rules and the
  intended mathematical model.

For each game, round income is reconstructed as:

```text
16 * sum(our fair charges) + sum(capped fraud payout for each reviewer that accepted it)
```

Round cost is reconstructed charge by charge:

```text
fair accepted: a
fair rejected: 1.5a
fraud accepted: min(a, c)
fraud rejected: 0
```

This is necessary because `performance` in `out/games.jsonl` is a cumulative leaderboard
snapshot. Games reviewed together can contain the same cumulative totals. The item-level
transactions still produce exact per-game economics. Totals reconcile to the final
cumulative net to rounding precision.

Structured logging is not stalled: `out/runs.jsonl` contains 71 records through game 28 and
`out/games.jsonl` contains all 28 settled games. `out/play.log` stopped at game 9 and is only
a stale console mirror created outside the structured logger. The earlier apparent cutoff at
game 19 came from reading the committed `data/` snapshot instead of live `out/` data.

One review-field bug was real. For accepted fraud above the secret payment cap, `review.py`
stored the capped payout as our charge. Round 28 therefore initially displayed 2,000 EUR for
the boiler despite the 7,313.49 EUR submission receipt. The reviewer now takes our own `a`
from `out/runs.jsonl` and records the capped amount separately as `paid_per_acceptance`.

The run log does **not** contain a git SHA, dirty-tree hash, prompt hash, price-table hash, or
process start identifier. Exact deployment attribution is therefore based on output
signatures where commit time is insufficient. Statements labelled "inferred" are not
directly proven by a recorded version identifier.

## The model being changed

Each item has a secret fair gross threshold `t`. Uncovered items have `t = 0`. The pipeline
estimated:

- coverage probability `p_covered`;
- a lognormal fair-value distribution with median `m` and log spread `sigma`;
- charge `a`, which earns `a` for sure if `a <= t` and may earn fraud income otherwise;
- acceptance limit `b`, which trades a 0.5a wrongful-rejection surcharge against paying a
  full fraudulent charge.

The theoretically correct reviewer cutoff is to reject when the probability that an incoming
charge is fair is below 2/3. Issuer charge and reviewer limit are independent decisions once
the belief about `t` is fixed. This independence matters because the later rule forcing
`b >= our a` is a heuristic, not a consequence of the payoff model.

## Strategy epochs actually observed

| ID | First scored game | Last scored game | Actual submitted behavior |
| -- | ----------------: | ---------------: | ------------------------- |
| S1 | 1 | 2 | One Gemini 3.7 Flash assessment with full price table and photos; fitted/default opponent model controls both `a` and conjugate `b`; low-coverage charge is 0; no live calibration. |
| S2 | 3 | 5 | S1 plus calibration from reviewed `t` bounds, initially service shift +0.511 and sigma floor 0.42; goods kept separate. |
| S3 | 6 | 6 | Three parallel assessments, earlier verdict retrieval, geometric aggregation, keyword caps, no photo, two-sided kind calibration; low-coverage charge still 0. |
| S4 | 7 | 7 | S3 plus flat 130 EUR on low-coverage items; old fitted opponent and conjugate reviewer model remain. |
| S5 | 8 | 8 | Temporary fitted field-acceptance mixture scales charges across coverage levels; still old reviewer model. This was rolled back. |
| S6 | 9 | 10 | Flat 130 EUR restored; covered charges still respond to the fitted opponent model and `b` still uses the conjugate opponent-charge update. |
| S6-fail | 11 | 11 | Same assessment family, but no valid submission because position 12 was absent from a legitimately gapped invoice. |
| S7 | 12 | 12 | Opponent fit removed from live pricing; `b` becomes a quantile of measured median error; calibration uses median residuals and valuables prompt changes; flat 130 EUR remains. |
| S8 | 13 | 16 | Reviewer limit is capped near 0.91 of median and raised to at least own charge for covered estimates; flat 130 EUR remains. This boundary is inferred from submitted `b/a` signatures. |
| S9 | 17 | 19 | Trade-level calibration is present, flat uncovered charge is 145 EUR, full-table three-Gemini assessment remains, and provisional submission is present. No Luna voice appears in a successful scored run. |
| S10 | 20 | 28 | Three Gemini range voices plus one blind Luna voice, log-median aggregation, trade-by-unit calibration, 175 EUR uncovered charge, market medians for wholly uninsured cases, and four-times-median valuables limits. Game 24 used three completed voices. The adaptive-review plugin was enabled in game 28 but made no change. |

The successful game-9 submission was the **second** of two submissions at 16:41:06 local.
It overwrote the first 0.64 seconds later, and its amounts exactly match the reviewed game.

## Change timeline and attribution

All times are Europe/Berlin on 2026-08-22.

| Time | Change | Commit or evidence | First affected live run | Assessment |
| ---- | ------ | ------------------ | ---------------------- | ---------- |
| 13:04 | Derived lognormal issuer and reviewer math, opponent model, simulator, and price table. | `16697f3`, merged as `05d70b9` | Pre-live foundation | Correct payoff decomposition, but opponent assumptions were not field-tested. |
| 13:35 to 13:55 | Case pipeline, deterministic invoice parser, real API, run log, and opponent fit from transactions. | `ba90784`, `8824fe0`, `6684243`, `ea10403` | 1 | Necessary product layer. The opponent fit later proved censored and misleading. |
| 14:06 to 14:58 | Gemini 3.7 Flash at low thinking, sigma cap 0.5, stated-value exact pricing, Luna fallback, and four retry attempts. | `72b6764`, `a5e4c45`, `4a4b954`, `8d9707a`, `f6a0e18` | 1 | Met the clock. The assessment function used one voice in games 1 to 5. Extra call records include extraction and globally mixed activity, so they are not evidence of an assessment ensemble. |
| After game 1, committed 15:13 to 15:16 | Reconstruct threshold bounds, calibrate medians, auto-review, and split service from goods. | `9d6cf90`, `9746ade` | 3 | Correct direction. It raised chronically low services, but early calibration was in-sample and based on very few cases. |
| After game 4, committed 15:52 to 16:11 | Three same-prompt runs, earlier-verdict retrieval, no photo, ancillary/duplicate caps, dash parsing, raw logging, and two-sided calibration. | `26ce0ff`, `3157c2f`, merged as `02ddf24` | 6 | Offline benchmark showed lower variance and +20 to +25 percent. It did not fix systematic coverage errors. |
| Between games 6 and 7 | Start charging 130 EUR on low-coverage items. | Run signature; later formalized in `a0a6a75` | 7 | Strong source of income because rejected fraud has no issuer downside and some reviewers pay it. |
| Game 8 only | Use fitted field acceptance to scale charges, including low-coverage items. | Run signature and decisions 24 to 25; implementation work `e0bfcb4` | 8 | Harmful. Calibration plus scaling stacked aggressive adjustments. The documented counterfactual is about 5,700 EUR worse than flat 130 on game 8. |
| Before game 9 | Roll back to flat 130. | Run signature | 9 | Correct rollback. Game 9 made 11,370.99 EUR of fraud income, although its estimator was still badly wrong. |
| 16:44 to 17:06 | Replace conjugate reviewer update with a quantile of measured median error and remove live opponent fitting. | `a0a6a75`, merged as `dfa5233` | 12 | Backtest improved review losses by 2,550 EUR versus submitted limits and 5,003 EUR versus rejecting all. Live losses still depended on bad medians. |
| After game 10, committed 17:09 to 17:14 | Allow position gaps; add valuables tiers; change calibration residual from mean to median. | `c8568f5`, `08f1ced`, merged as `938d918`, `ba46b9a` | 12 | Position-gap fix was essential. Valuable tiers were directionally right but did not prevent game-12 art underpricing. |
| After game 12, inferred before game 13 | Cap reviewer spread near 0.22 and enforce `b >= a` on covered estimates. | Submitted `b/a` signature; later committed in `752fb19` / `343fd87` | 13 | Reduced blanket penalties but violated issuer/reviewer independence and transmitted high issuer estimates into wrong accepts. |
| 17:54 to 18:01 | Hierarchical trade calibration, price expansion, 145 EUR uncovered charge, and limit consistency. | `752fb19`, merged as `343fd87` | 17 for trade shifts and 145 EUR | Trade granularity addressed a real error pattern, but game 17 showed that table anchors and trade shifts could still be very wrong per item. |
| Before game 17 | Provisional submission before full assessment. | Run record contains `provisional_submission`; operational work `bb4c00e` | 17 | Correct reliability improvement. It limits a repeat of game 11. |
| 18:21 | Change uncovered charge to 175 EUR and use item median when an entire case is uninsured. | `472dbac`, merged as `c559731` | 20; whole-case branch first used in 28 | Games 17 to 19 still submitted 145 EUR. Game 28 correctly found ten uncovered items and earned 5,524.58 EUR with the whole-case branch. |
| 18:38 to 18:47 | Recalibrate historical table rows and add unseen claim types. | `efb9125`, `708d448`, merged as `6dc6b03` | 20 | Active in the same S10 bundle, so its isolated value is not measurable. |
| 18:48 dry run; committed 18:52 to 18:56 | Three Gemini voices with low/high ranges, one lean Luna voice without the table, log-median aggregation, unit-level calibration, and 4x valuables limit. | Dry game-0 run at 16:48 UTC; `87df561`, merged as `e023599` | 20 | Operationally reliable in games 20 to 28, but game 27 showed that the valuables limit can dominate any assessment benefit. |
| 20:25 | Guarded reviewer feedback plugin. | `5e44f82` | 28 | It observed game 27's fraud-dominated review loss, kept uplift at 1.0, and made no change. |

## Per-run results

`Fair` and `fraud` count our positive charges after settlement. Penalty and wrong-accept
columns isolate avoidable reviewer losses, not total costs.

| Game | Local submit | Epoch | Sec | Fair | Fraud | Income | Cost | Round net | Cumulative net | Standing | Penalty | Wrong accept |
| ---: | ------------ | ----- | --: | ---: | ----: | -----: | ---: | --------: | -------------: | -------: | ------: | -----------: |
| 1 | 15:00:09 | S1 | 9.38 | 9 | 4 | 19,946.87 | 6,505.59 | +13,441.28 | +13,441.28 | 3 | 1,848.53 | 348.00 |
| 2 | 15:12:41 | S1 | 4.11 | 2 | 0 | 13,119.52 | 2,764.29 | +10,355.23 | +23,796.51 | 2 | 155.00 | 0.00 |
| 3 | 15:25:20 | S2 | 4.82 | 0 | 0 | 0.00 | 0.00 | 0.00 | +23,796.51 | 2 | 0.00 | 0.00 |
| 4 | 15:38:00 | S2 | 7.89 | 2 | 4 | 12,420.36 | 8,573.36 | +3,847.00 | +27,643.51 | 2 | 553.75 | 3,680.03 |
| 5 | 15:50:37 | S2 | 6.87 | 6 | 4 | 14,482.25 | 13,485.24 | +997.01 | +28,640.52 | 2 | 2,352.63 | 3,206.39 |
| 6 | 16:03:16 | S3 | 8.48 | 1 | 0 | 10,338.88 | 3,098.01 | +7,240.87 | +35,881.39 | 2 | 382.50 | 0.00 |
| 7 | 16:15:52 | S4 | 6.88 | 3 | 3 | 24,301.90 | 15,010.61 | +9,291.29 | +45,172.68 | 2 | 3,763.44 | 1,774.65 |
| 8 | 16:28:48 | S5 | 25.90 | 11 | 24 | 55,816.20 | 47,165.43 | +8,650.77 | +53,823.45 | 2 | 5,305.04 | 6,048.37 |
| 9 | 16:41:06 | S6 | 6.22 | 2 | 14 | 30,109.39 | 10,614.38 | +19,495.01 | +73,318.45 | 2 | 1,872.38 | 3,017.45 |
| 10 | 16:53:44 | S6 | 6.40 | 2 | 4 | 25,164.88 | 63,057.88 | -37,893.00 | +35,425.45 | 5 | 20,419.37 | 0.00 |
| 11 | none | S6-fail | none | 0 | 0 | 0.00 | 36,016.63 | -36,016.63 | -591.18 | 7 | 12,005.57 | 0.00 |
| 12 | 17:18:57 | S7 | 4.09 | 5 | 7 | 29,135.21 | 42,231.60 | -13,096.39 | -13,687.58 | 7 | 11,020.08 | 3,850.89 |
| 13 | 17:31:51 | S8 | 20.81 | 12 | 5 | 20,817.20 | 14,611.15 | +6,206.05 | -7,481.53 | 7 | 1,133.29 | 0.00 |
| 14 | 17:44:23 | S8 | 15.23 | 1 | 12 | 2,600.00 | 914.56 | +1,685.44 | -5,796.10 | 7 | 304.85 | 0.00 |
| 15 | 17:56:53 | S8 | 7.63 | 18 | 11 | 42,998.29 | 36,338.04 | +6,660.25 | +864.15 | 7 | 8,120.72 | 928.49 |
| 16 | 18:09:43 | S8 | 19.86 | 0 | 2 | 390.00 | 0.00 | +390.00 | +1,254.15 | 7 | 0.00 | 0.00 |
| 17 | 18:22:07 | S9 | 6.49 | 12 | 8 | 46,587.72 | 91,049.44 | -44,461.72 | -43,207.56 | 9 | 20,629.57 | 7,095.55 |
| 18 | 18:34:47 | S9 | 9.04 | 7 | 7 | 28,586.86 | 47,021.67 | -18,434.81 | -61,642.37 | 8* | 12,917.88 | 778.53 |
| 19 | 18:47:20 | S9 | 4.01 | 5 | 4 | 45,001.70 | 23,362.93 | +21,638.77 | -40,003.61 | 8 | 4,013.74 | 6,719.09 |
| 20 | 19:00:00 | S10 | 6.85 | 3 | 3 | 25,388.12 | 23,895.30 | +1,492.82 | -38,510.78 | 8 | 6,201.62 | 0.00 |
| 21 | 19:12:35 | S10 | 3.99 | 0 | 2 | 2,256.06 | 800.64 | +1,455.42 | -37,055.36 | 8 | 0.00 | 800.64 |
| 22 | 19:25:17 | S10 | 8.52 | 0 | 1 | 12,475.36 | 0.00 | +12,475.36 | -24,580.00 | 7 | 0.00 | 0.00 |
| 23 | 19:37:50 | S10 | 3.34 | 2 | 1 | 5,061.44 | 6,645.75 | -1,584.31 | -26,164.32 | 7 | 1,358.83 | 1,698.13 |
| 24 | 19:50:39 | S10 | 15.52 | 6 | 5 | 73,917.91 | 33,000.50 | +40,917.41 | +14,753.09 | 5 | 7,322.75 | 1,296.43 |
| 25 | 20:03:08 | S10 | 6.59 | 10 | 5 | 33,612.41 | 44,661.91 | -11,049.50 | +3,703.60 | 5 | 8,871.32 | 1,457.80 |
| 26 | 20:15:45 | S10 | 6.43 | 7 | 5 | 24,251.47 | 21,688.57 | +2,562.90 | +6,266.50 | 5 | 358.46 | 4,517.21 |
| 27 | 20:28:21 | S10 | 4.12 | 0 | 4 | 24,350.00 | 55,906.81 | -31,556.81 | -25,290.31 | 6 | 0.00 | 48,274.57 |
| 28 | 20:41:08 | S10 | 13.66 | 0 | 10 | 5,524.58 | 0.00 | +5,524.58 | -19,765.73 | 6 | 0.00 | 0.00 |

`8*` is the rank in the cumulative snapshot shared with game 19. The exact intermediate
rank after game 18 is not preserved. Each displayed row is rounded independently while the
cumulative column carries unrounded half-cent penalties forward, so summing the displayed
round nets can differ from the final cumulative value by a few cents.

## Non-scored and duplicate run records

`out/runs.jsonl` contains 71 records and 28 successful submission records across 27 distinct
games; game 11 has none and game 9 has two. The other records matter operationally but must
not be treated as separate scored strategies:

- **24 game-0 dry runs.** Seventeen before game 1 compared Gemini 3.5, 3.6, 3.7, and Luna
  behavior and latency. Six later dry runs exercised changing prompts and prices. The last,
  at 18:48 local, is the first record of the four-voice Gemini-plus-Luna design.
- **16 late HTTP 403 records.** These are game 2 once, game 6 twice, game 7 once, game 8
  three times, game 11 twice, game 13 once, game 16 twice, game 19 three times, and game 27
  once. They occurred after a successful submission or after the window was already lost
  and did not change settlement.
- **Three game-11 validation failures.** Each assessment returned the legitimate gapped set
  of positions, and each failed before submission. The two subsequent 403 records are late
  retries of the same failed round.
- **Two successful game-9 records.** Both reached the API in the same second. The second was
  submitted 0.64 seconds later, overwrote the first, and matches every reviewed amount.

Call counts in some records are inflated because `llm.calls` was global. Raw assessment
arrays and final API response amounts are stronger evidence than the call-count field.

## Why each run went right or wrong

### Game 1: profitable launch, low service values

What went right: the complete path submitted in 9.38 seconds. Nine charges were fair and
generated 19,946.87 EUR of income. The model correctly excluded several unrelated lines.

What went wrong: service medians were systematically low. Rug cleaning, electrical
inspection, cleaning, moisture measurement, and room drying were charged at roughly one
half to one third of demonstrated fair bounds. Betterment and duplicate equipment produced
four fraud charges. Low `b` rejected many fair opponent charges, adding 1,848.53 EUR in
penalties. The round proved the product but invalidated the calibration.

### Game 2: accurate coverage and near-threshold goods

What went right: all seven coverage decisions were correct. The speaker charge 286.99 was
below `t >= 310`, and TV charge 532.98 was below `t >= 555`. There were no wrong accepts and
the run took 4.11 seconds.

What went wrong: both fair charges were still slightly conservative and the speaker limit
caused 155 EUR of penalty. The larger lesson was that the game-1 positive service shift
could not safely be applied to goods.

### Game 3: defensively correct zero, missed fraud income

What went right: both items were uncovered and the model submitted zero charge and zero
limit, producing zero loss.

What went wrong: under the game payoff, a rejected fraudulent charge has no issuer cost.
Submitting zero therefore left the field's wrongful-accept revenue unused. Later flat
uncovered charges addressed this.

### Game 4: positive only because reviewers paid fraud

What went right: ten excluded or unclaimed lines were left at zero. The AV receiver and
damaged plug were charged fairly.

What went wrong: TV, speaker, diagnostic report, and vehicle charges were fraud. The model
overvalued goods and then set reviewer limits from those same high estimates, causing
3,680.03 EUR in wrong accepts. Fraud payments of 5,865.64 EUR kept the round positive, so
round net alone would overstate model accuracy.

### Game 5: coverage semantics became the bottleneck

What went right: six positive charges were fair, and the run remained marginally positive.

What went wrong: six items assigned low or zero coverage had positive expert thresholds,
including technician hours, vehicle lines, table disposal, and delivery/assembly. That lost
fair income and created 2,352.63 EUR of penalties. Pipe repair, dryer, and cleaning were
overpriced and helped create 3,206.39 EUR in wrong accepts. The same prompt was simultaneously
too strict on coverage and too generous on selected prices.

### Game 6: ensemble stability on a simple case

What went right: the consolidated TV and speaker charge was fair, the diagnostic line was
correctly excluded, and there were no wrong accepts. The three-run assessment completed in
8.48 seconds despite one call falling back to Luna.

What went wrong: the fair electronics charge was below the demonstrated threshold and the
reviewer incurred 382.50 EUR of penalty. This case was too small to validate the ensemble's
coverage behavior.

### Game 7: good net from bad asymmetric decisions

What went right: living-room air conditioner, its installation, and console were fair. The
new flat uncovered charge monetized a freight line. Fraud payments generated 6,985.42 EUR.

What went wrong: the model copied the same value and similar coverage belief to the
unaffected kitchen unit and installation. Those were fraud, while low limits on the fair
living-room lines caused 3,763.44 EUR of penalties. The positive net depended heavily on
reviewer mistakes, not on correct assessment.

### Game 8: aggressive mixture failed out of sample

What went right: eleven fair items and unusually high field acceptance produced 55,816.20
EUR of income. The round demonstrated that fraud income is real.

What went wrong: 24 of 35 positive charges were fraudulent. The fitted mixture stacked on
top of calibration and pushed both supposedly covered and uncovered lines upward. It caused
6,048.37 EUR of wrong accepts and reduced fair-charge income. The 25.90-second run also broke
the repository's under-20-second pipeline target. Contemporaneous replay put flat 130 about
5,700 EUR ahead, so the policy was rolled back.

### Game 9: best early result, poor estimator

What went right: the final submission correctly charged tree removal and machinery below
their fair bounds. Flat 130 charges plus field mistakes generated 11,370.99 EUR of fraud
income, producing +19,495.01 EUR.

What went wrong: only 2 of 16 positive charges were fair. Roof repair and carpentry were
classified as covered although the expert rejected them, while disposal values were too
high. Wrong accepts cost 3,017.45 EUR. Two live submissions and contaminated global LLM-call
logging produced duplicate records; only the second can be linked to settlement. The high
net should not be interpreted as a high-quality threshold model.

### Game 10: valuation tail failure

What went right: coverage was correct on all six items and there were no wrong accepts.

What went wrong: an explicitly premium stolen watch had median 1,392.48 while `t >= 7,225`.
The 1,260.59 charge left most issuer income unused, and `b = 980.32` rejected nine fair
watch charges. Cash was under-limited too. Penalties reached 20,419.37 EUR. This was a pure
valuation and reviewer-limit failure, not a coverage failure.

### Game 11: pipeline failure, no model decision reached production

What went right: nothing material reached the API.

What went wrong: invoice positions were 1 to 11 and 13 to 23. The assessment correctly
returned that set, but validation expected a contiguous sequence and rejected it three
times. Later retries hit 403 after the window. With no submission, every limit defaulted to
zero, income was zero, and fair-charge rejection cost 36,016.63 EUR. This is the clearest
case where product robustness dominated strategy quality.

### Game 12: both tails wrong after reviewer rewrite

What went right: five art-related lines were recognized as covered and generated income.
The new pipeline completed in 4.09 seconds.

What went wrong: the first six craftsman charges were 1.5 to 2 times fair bounds and all
became fraud. Painting assessment, stabilization, and restoration were 2 to 3 times too low,
causing 11,020.08 EUR of penalties. Wrong accepts added 3,850.89 EUR. Replacing the reviewer
formula did not help because the fair-value distribution itself was misspecified.

### Game 13: broad plumbing coverage, conservative parts

What went right: 12 charges were fair, all 5 known-excluded lines were treated with a zero
limit, and there were no wrong accepts. The strategy returned to positive net.

What went wrong: several copper parts and small materials were undercharged and under-limited,
creating 1,133.29 EUR of penalties and leaving fair income unused. One assessment call took
20.56 seconds and total time was 20.81 seconds, slightly outside the target.

### Game 14: uninsured-case exploit mostly worked

What went right: all lines were assessed at zero coverage and received flat 130 charges with
zero limits. Twelve charges were fraud, but reviewer mistakes paid 520 EUR, and one assembly
charge was exactly fair. Total cost stayed below income.

What went wrong: the model missed that assembly item as covered and rejected incoming fair
assembly and apprentice charges, adding 304.85 EUR of penalties. Six logged calls for a
three-run assessment again show global call-log contamination.

### Game 15: many fair lines, too many false exclusions

What went right: 18 charges were fair across a complex 29-line plumbing, drying, and furniture
case. Fair income outweighed review losses.

What went wrong: the model assigned low coverage to multiple lines the expert paid, including
insulation removal, room drying, technician work, furniture removal/replacement, and
assembly. Flat charges recovered some issuer income but zero limits caused 8,120.72 EUR of
penalties. Helper hours and pipe repair were overvalued, adding 928.49 EUR in wrong accepts.

### Game 16: clean uninsured classification

What went right: both lines were fraudulent under the policy, both received flat 130, three
reviewer acceptances paid 390 EUR, and limits at zero incurred no cost.

What went wrong: one voice took 19.62 seconds and total time reached 19.86 seconds, leaving
almost no margin against the internal latency target.

### Game 17: full-table consensus amplified median error

What went right: the run was fast at 6.49 seconds, provisional submission existed, and the
model correctly excluded duplicate labor, catering, and electricity. Twelve charges were
fair.

What went wrong: major fair work was far too low: floor removal 556 versus `t >= 1,690`,
drying boreholes 283 versus `t >= 1,014`, assessment 174 versus `t >= 620`, and skilled
hours 202 versus `t >= 380`. Other lines were far too high: large-area drying 4,267 versus
`t < 2,732`, disinfection 456 versus `t < 197`, and waste 162 versus `t < 88`. This produced
20,629.57 EUR of penalties and 7,095.55 EUR of wrong accepts. The three Gemini voices shared
the same full table, so agreement was correlated anchoring rather than independent evidence.

### Game 18: continued underpricing, not the documented new model

What went right: seven charges were fair, obvious electricity/catering/duplicate lines were
rejected, and the run took 9.04 seconds.

What went wrong: laminate supply, laminate removal, skirting, dryers, and leak detection were
all materially undercharged and under-limited. Penalties reached 12,917.88 EUR. The wall
painting line was overpriced and caused the main wrong accept. Most importantly, the run
used three Gemini calls and old raw logs. It cannot validate the Luna/ranges change described
as "live from game 18" in the benchmark document.

### Game 19: strong recovery with familiar errors

What went right: recurring pool-case services were priced much closer to demonstrated values
than in game 1. Five fair charges plus 14,943.78 EUR of fraud income generated 45,001.70 EUR.
The run took 4.01 seconds.

What went wrong: combined drying was charged 1,844.54 against `t < 1,373.59` and caused
6,071.09 EUR of wrong accepts. Natural-stone betterment was again fraud. Electrical
inspection had `p_covered = 0.5`, which gave a positive charge but zero limit and caused
1,863.91 EUR of penalties. This successful submission still used three Gemini calls. The
four-voice resubmission began afterward and received 403.

### Game 20: correct coverage, reviewer penalties consumed the margin

All six coverage calls were correct: three air-conditioning lines were fair and three fees
were fraud. The fair unit was under-limited, however, creating 6,184.53 EUR of the round's
6,201.62 EUR penalty. Fraud income of 175 EUR left only +1,492.82 EUR net.

### Game 21: profitable fraud despite two false coverage calls

Both laptop diagnosis and repair charges were fraud even though the model assigned full
coverage. Review limits wrongly accepted 800.64 EUR, but other reviewers paid 2,256.06 EUR
of our fraud, so the round finished +1,455.42 EUR. Positive net again hid a threshold error.

### Game 22: one false-positive item produced a large payout

The single kitchen air-conditioner line was fraud. With `p_covered = 0.5825`, the strategy
charged 1,559.42 EUR but kept `b = 0`. Eight reviewers paid it, yielding +12,475.36 EUR with
no review cost. This was profitable issuer risk and conservative reviewer behavior.

### Game 23: both sides of the bicycle decision were wrong

The bicycle recovery line was fraud but received full coverage and a positive limit, causing
1,698.13 EUR of wrong accepts. The repair and labor lines were fair but under-limited, adding
1,358.83 EUR of penalties. The round lost 1,584.31 EUR.

### Game 24: strongest S10 round, with one dropped voice

Six charges were fair and five were fraud. Fair charges plus 22,038.39 EUR of fraud payments
generated 73,917.91 EUR of income and +40,917.41 EUR net. One Gemini voice did not complete,
but the remaining two Gemini voices and Luna produced a valid submission in 15.52 seconds.
Review losses were still 8,619.18 EUR, mainly penalties on billiard-related fair items.

### Game 25: coverage misses overwhelmed ten fair charges

Ten charges were fair, but a skilled-worker line was assigned zero coverage and charged only
175 EUR, accounting for 4,832.51 EUR of penalties. Total penalties reached 8,871.32 EUR and
wrong accepts added 1,457.80 EUR. The round lost 11,049.50 EUR despite broad fair coverage.

### Game 26: fair income offset expensive premium-material accepts

Seven charges were fair and five were fraud. Reviewer penalties were low at 358.46 EUR, but
the premium designer tiles and related materials were false positives. Wrong accepts cost
4,517.21 EUR. Fair income was sufficient for a +2,562.90 EUR result.

### Game 27: the valuables limit caused the batch's largest regression

All four charges were fraud. The model treated robbery compensation as covered, estimated a
16,262.90 EUR median, submitted `a = 13,910.25`, and set `b = 65,051.60` through the special
valuables rule. Our fraud earned 24,350 EUR, but wrong accepts cost 48,274.57 EUR and total
review cost reached 55,906.81 EUR. The round lost 31,556.81 EUR. This is direct evidence to
remove the 4x valuables limit and the `b >= a` coupling before changing charge estimation.

### Game 28: correct all-uninsured classification and clean limits

All four voices classified all ten flooded-basement lines as uncovered because surface-water
flooding was not insured. The whole-case branch charged market medians, including 7,313.49 EUR
for the boiler, while every limit stayed zero. Capped payments from reviewer mistakes yielded
5,524.58 EUR with no review cost, taking cumulative net to -19,765.73 EUR at rank 6. Total
runtime was 13.66 seconds; the slowest Gemini voice took 13.27 seconds. The adaptive-review
plugin correctly saw fraud-dominated history, applied no uplift, and changed no limits.

## What demonstrably helped

### Deterministic extraction and structured logging

Games normally finished in 4 to 10 seconds. Deterministic table parsing avoided unnecessary
LLM calls and preserved the one-minute window. Raw assessment, calibrated estimate, and
submission logging made the later diagnosis possible.

### Settlement reconstruction and calibration

Recovering lower and upper bounds on `t` exposed the game-1 service underpricing and game-4
goods overpricing. Kind separation prevented the service correction from automatically
inflating goods. Later use of both bounds and median residuals was more robust than a
one-sided mean.

### Retrieval plus three-run aggregation

The offline benchmark found about +20 to +25 percent versus one base call and materially
lower run-to-run variance. Live games 6 onward also avoided single-call price outliers more
often. Its benefit was stability, not independence or semantic correction.

### Flat uncovered charging

Games 7, 9, 14, and 16 prove that some reviewers pay charges on items the expert rejects.
Because issuer downside is zero when fraud is rejected, a small positive charge is rational.
Flat pricing was safer than scaling by a calibrated median, as game 8 showed.

### Position-gap handling and provisional submission

The gap fix directly prevents another game-11 loss. Provisional submission from game 17
onward provides a recoverable baseline before the full assessment finishes.

## What demonstrably hurt

### Censored opponent fitting for the reviewer limit

The fit skipped zero-amount rejected fraud, exactly the observations needed to learn the
low tail. It estimated charge bias near -0.86 and fed that through an amplified conjugate
formula. The resulting limits were sometimes above an already overestimated median. The
documented games-1-to-8 backtest found the submitted reviewer policy worse than blanket
rejection.

### Game-8 fitted charge mixture

The offline benchmark priced raw estimates while live code priced calibrated estimates.
Combining both shifted covered charges over `t`. This was an objective mismatch between the
bench and production path, not ordinary sampling noise.

### Full-table correlated ensemble

Three identical model calls receiving the same median anchor are not three independent
measurements. On games 1 to 17, close agreement was associated with larger error than
disagreement. Game 17 is the clearest live example.

The S10 range-plus-blind-voice design improved evidence diversity and completed every game
from 20 to 28 under the 20-second target. It did not eliminate systematic coverage errors:
games 21, 23, 26, and 27 still show confident false positives.

### Coupling `b` to own `a`

The mathematical decomposition says issuer charge and reviewer limit are independent given
the belief about `t`. Forcing `b >= a` makes a high issuer estimate mechanically increase
reviewer exposure. Game 17's large-area drying and disinfection lines show the failure mode.
It is a tactical guard against penalties, not a coherent posterior decision rule.

### Four-times-median valuables limit

Game 27 is a direct live failure. One false-positive coverage call raised the acceptance
limit to 65,051.60 EUR and caused 48,274.57 EUR of wrong accepts. The rule was introduced to
avoid the game-10 and game-12 valuable-item penalties, but its downside is much larger when
coverage is wrong.

Reject-all remains a useful diagnostic baseline, but it is not a safe production default.
An exact replay of games 20 to 28 puts avoidable reviewer loss at 82,157.76 EUR under
submitted limits versus 52,220.85 EUR under `b = 0`; however, excluding game 27 reverses
the result and makes reject-all 14,521.54 EUR worse. The practical fix is to remove the 4x
valuables exception and bound extreme reviewer exposure while retaining positive limits on
credible fair items.

## Changes that remain unproven or not isolated live

- The 175 EUR charge and whole-case market-median branch worked in game 28, but one all-fraud
  case does not identify the best charge level.
- Three Gemini range-table voices plus one blind Luna voice ran in games 20 to 28, but its
  value is not isolated from the table and calibration changes shipped in the same bundle.
- Log-median aggregation, trade-by-unit calibration, and expanded table rows are likewise
  active but not separately identified.
- Monte Carlo pricing, HMM opponent forecast, and reviewer-feedback plugin.

The reviewer-feedback plugin was enabled in game 28 but deliberately made no change, so its
active adjustment path remains untested live.

## Systemized problem taxonomy

### P1. Version and deployment identity is missing

Symptoms:

- Run records cannot name the code, prompt, price table, or calibration data that produced
  a submission.
- Games 18 and 19 contradict the documented live strategy.
- The committed `data/` snapshots stop at game 19 while live `out/` logs continue, which can
  look like a logging outage when the wrong source is queried.
- Python imports can stay stale in a long-running play process while CSV data can be read
  dynamically, allowing a mixed version within one process.
- The current source has 175 EUR uncovered pricing, but games 17 to 19 submitted 145 EUR.

Consequence: causal attribution is partly forensic and some changes cannot be evaluated.

Required control: log git SHA, dirty diff hash, strategy ID, prompt hash, price-table hash,
calibration game IDs, requested and actual models, process start time, and provisional/final
submission identifiers in every run.

### P2. Coverage and value are entangled

Symptoms:

- A low-coverage line still carries a market median, and heuristics use both inconsistently.
- False exclusions create both lost issuer income and reviewer penalties.
- False inclusions combine overcharging with wrong accepts.
- Betterment, ancillary work, duplicates, and case causality recur as prompt-level semantic
  errors.

Consequence: one classification mistake affects both roles and can dominate the round.

Required control: score and calibrate coverage separately from conditional fair value. Keep
explicit error metrics by case family and semantic rule, not only aggregate net.

### P3. The median estimator has structural anchors

Symptoms:

- Full-table medians cause three voices to agree on the same wrong rate.
- Luxury and art tails are badly underpriced.
- Metered, flat, hourly, and piece work within one trade have different residuals.
- Errors are bidirectional, so a single global multiplier cannot solve them.

Consequence: large fair items are undercharged and under-limited; overestimated items become
fraud and are wrongly accepted.

Required control: use diverse evidence sources, unit-aware calibration, and temporal
out-of-sample residuals. Treat table rows as ranges or priors, not answers.

### P4. Reviewer policy is used to compensate for estimator failure

Symptoms:

- First the conjugate opponent model inflated `b`.
- Then measured spread lowered `b` too much on undervalued items.
- Then spread was capped and `b` forced above own charge.
- Then valuables received a four-times-median exception, which game 27 showed can accept a
  large field of fraudulent charges after one coverage error.

Consequence: each patch moves loss between penalties and wrong accepts without fixing the
underlying threshold belief.

Required control: evaluate reviewer decisions directly against every historical incoming
charge in walk-forward order. Keep `a` and `b` independent and select `b` from a calibrated
fairness probability, not from own charge.

### P5. Backtests do not always reproduce production

Symptoms:

- The game-8 mixture was selected on raw estimates but production used calibrated ones.
- Some benchmark lesson sets include information unavailable at the historical decision
  time.
- Variant calibration can be fitted on different model outputs than the ones being scored.
- Team participation and acceptance behavior changed rapidly across early games.

Consequence: offline rank improvements can reverse live.

Required control: replay the exact production graph with only data available before each
game, including parser, prompt, table, calibration, pricing, and opponent population.

### P6. Failure handling was added after the largest operational loss

Symptoms:

- Strict position validation caused game 11 to submit nothing.
- Nineteen later/failed attempts in the log are 16 HTTP 403 retries and three validation
  failures after or during lost windows.
- Game 9 has two successful submissions in the same second.
- Global `llm.calls` mixes concurrent work, so some run call counts are false.
- Games 8 and 13 exceeded the internal 20-second target; game 16 nearly did.

Consequence: the system can lose a full round or corrupt audit evidence even when a model
answer exists.

Required control: submit a valid provisional baseline immediately, use a monotonic deadline,
cancel late work, make per-run logging local rather than global, and never retry submission
after the authoritative close time.

## Prioritized corrective plan

### 1. Make every submission reproducible

Create an immutable `strategy_manifest` at process start and include it in provisional and
final records. Refuse a live start if the code or data hash changes underneath the process.
This is the prerequisite for learning from later runs.

### 2. Preserve the reliability floor

Keep deterministic parsing, position gaps, per-item defaults, and provisional submission.
Make final submission an atomic replacement only when all items validate before a fixed
deadline. Remove post-window retries.

### 3. Rebuild evaluation as strict walk-forward replay

For game `g`, allow only settlements from games `< g`. Replay the exact assessment output,
calibration, charge, and limit paths. Report issuer fair income, issuer fraud income,
baseline review cost, penalty surcharge, and wrong-accept cost separately.

### 4. Decouple `a` and `b`

Remove `b >= a` and the four-times-median valuables exception. Fit or calibrate
`P(t >= x)` for an incoming charge `x` from threshold bounds and case features, then apply
the 2/3 cutoff. Compare it against simple fixed fractions of median and reject-all in
walk-forward settlement. Keep `b = 0` as an evaluation baseline only; its apparent recent
win comes from one extreme game and it overpays rejection fees in the remaining batch.

### 5. Calibrate coverage and value separately

Maintain coverage reliability by semantic family: causal relation, betterment, ancillary,
duplicate, pre-existing damage, and no quantity. Conditional on coverage, maintain residuals
by trade and unit with shrinkage. Do not let `t = 0` coverage misses act as ordinary price
residuals.

### 6. Use genuinely diverse voices only when they fit the clock

The range-table Gemini plus no-table Luna design is a plausible diversity improvement, but
it must first pass a clean walk-forward replay and then one versioned live run. Record dropped
voices and aggregate only complete item sets. Three identical full-table calls should be
treated as variance reduction, not independent confirmation.

### 7. Keep uncovered charging simple until its objective is replayed exactly

Flat charging has live evidence. The fitted mixture and whole-case market-median experiment
do not. Select the flat amount from historical fraud acceptance using only earlier games and
check it against the production calibrated estimates before changing it.

## Final assessment

The original mathematical insight was largely sound: fair charges dominate issuer value,
coverage mistakes are expensive, and wrongful rejection costs only an incremental 0.5a.
The implementation lost money when it replaced uncertain threshold estimation with correlated
anchors and then tried to compensate through reviewer-limit heuristics.

The team did learn quickly. It built settlement recovery, live calibration, retrieval,
benchmarks, provisional submission, and several useful safeguards within hours. The missing
layer was experimental and deployment discipline. Without exact strategy identity and strict
walk-forward replay, a good offline idea could reach one game in a different form, be rolled
back, or be documented as live when it never produced a scored submission.

The next improvement should therefore not be another pricing formula. It should be a
reproducible, versioned decision path that makes the existing evidence trustworthy enough to
choose the next formula.
