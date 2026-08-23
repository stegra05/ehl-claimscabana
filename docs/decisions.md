# Decisions

Append-only log of decisions and why. Date, decision, reason, alternative rejected.

## 2026-08-22

1. **Deterministic invoice parser first, LLM only as fallback.** The case PDFs are generated
   with a fixed ITEMS table. Parsing the text layer costs 0 tokens and 0 s and guarantees the
   printed POS numbers, which are the submission index. Rejected: always extracting via LLM
   (a second call, 5 to 10 s, index errors would misprice every item after the shift).
2. **One LLM call for coverage and price together.** Policy, description, items and photos
   belong in one context; two calls would double latency. Rejected: separate coverage
   classifier.
3. **Gemini 3.7 Flash, thinking high, with 3.6 Flash raced in parallel.** Team decision to use
   Gemini (key provided) instead of GPT-5.6 Luna. 3.7 returns 503 under load; sequential
   retries took the test case to 27 s, racing both takes 7 to 15 s. OpenAI dependency removed
   instead of kept as a switch.
4. **Charge `a` = argmax of expected income over a lognormal belief; limit `b` = Bayes
   threshold at P(fair | price) = 2/3.** Derived in `docs/math.md`. The common newsvendor
   fractile 0.4 is wrong here because wrongful rejection costs 0.5a extra, not 1.5a.
5. **Coverage thresholds: `b = 0` when p_covered < 2/3, `a = 0` when p_covered < 0.5.** An
   uncovered item has `t = 0`; doubt makes us a strict insurer but a normal issuer, since
   charging an uncovered item costs nothing if rejected.
6. **Sigma from the LLM's 10/90 interval, inflated 1.5x, floor 0.2 (0.05 when the documents
   state the value), cap 0.8.** LLM intervals are overconfident; simulation shows
   overconfidence costs more than caution (claiming 0.10 at true 0.20: -40% net, claiming
   0.30: -22%).
7. **Play fair by default, no fraud premium.** Simulated early fields (many 0/0 teams, naive
   limits) reward fair pricing: +130 fair vs +9 aggressive in round 1. Opponents' limits
   are only exploited after `fit.py` sees evidence (limit_bias > 0) in transactions.
8. **Cautious default opponent model (bias -0.05, sigma 0.3); refit from leaderboard
   transactions with forgetting 0.8, minimum 20 observations.** A wrong tight model costs
   15%; fitting to a loose field gains almost nothing, so the default leans safe.
9. **Auto-submit immediately, human override per item afterwards.** Last write wins at the
   API; a submitted safe value beats a perfect value that misses the minute. Rejected:
   approval step before submit.
10. **Price table `data/prices.csv` is raw market data in the prompt, not the answer.** LLMs
    anchor on numbers labelled as reference; the policy and description values come first
    (case 0 states the value outright).
11. **Every LLM call metered into `out/runs.jsonl`.** Needed to compare models (Luna vs
    Gemini 3.7 vs 3.6) on tokens and latency with real cases.
12. **Scoring is total money, so risk neutral.** No variance penalty, no correlation handling
    across items, cap `c` ignored (only binds at 4x fair value), no LP (nothing couples items).
13. **Pre-commit hook allows `.env.example`, blocks `.env` and key patterns.** Keys live only
    in `.env`; `cases/` (375 MB encrypted zips) and `out/` are gitignored.

## Open

- Leaderboard team name for `C2F_TEAM` (needed for the opponent fit from game 2 on).
- Whether `t` for repair cases includes VAT exactly as we assume (gross).
- Retune `SIGMA_MIN` and `SIGMA_INFLATION` once `performance` counters show our wrongful
  reject and fraud-accept rates after a few games.

## 2026-08-22, later

14. **Stated value = known `t`: charge exactly it, accept up to it plus 1%.** Case 0 says the
    bike is "worth 420 Euros" and the policy pays market value; a symmetric belief around 420
    gave `b = 411.5`, which would wrongly reject every fair charge of 412 to 420 and cost
    `1.5a`. Now `a = 420`, `b = 424.20`. The 1% margin means accepting a fraud of up to 4.20
    over `t`, which is cheap next to the penalty. Replaces the earlier `value_stated` sigma
    floor of 0.05 (decision 6).
15. **Thinking level low for the live assessment, three Gemini models raced (3.7, 3.6, 3.5).**
    On three synthetic samples low took 3 to 12 s, medium and high 10 to 38 s, with the same
    coverage decisions and similar prices. 3.7 and 3.6 both returned 503 at the same time
    once; with three models and five retries each no sample failed. `SIGMA_MAX` lowered to
    0.5: at 0.8 the lognormal tail pushed `a` above `b`.
16. **Synthetic sample cases in `samples/`** (contents cap and deductible, German water damage
    with an unaffected room, car glass with an unrelated item) exercise coverage, stated
    caps and craftsman pricing without the API: `uv run python -m c2f.run sample samples/<dir>`.
    Verified: balcony exclusion, unaffected room, 800 EUR device cap and stated 89 EUR value
    all handled. Deductibles are not applied per item; unclear how the organizers treat them.
17. **Sigma inflation 1.0 (was 1.5), default opponent charge_sigma 0.15 (was 0.3).**
    `c2f/evaluate.py` on synthetic cases with known `t`: coverage 27/27, stated values and
    caps 21/21, but all 21 true values inside the 80% interval means the intervals were far
    too wide, and the resulting `b` of 0.76 to 0.88 median rejected fair charges at 0.9 `t`
    (net -974 against a fair opponent). Tighter sigma and a more informative opponent model
    lift `b` to 0.92 to 0.95 median at sigma 0.2 to 0.3. The fit replaces the default from
    game 2 on. Caveat: the craftsman prices in the eval come from our own table, so the
    price error of 0.00 says nothing about real market accuracy.

## 2026-08-22, after game 4

18. **Assessment = lessons prompt, three Flash runs aggregated, keyword caps, no photo.**
    Twelve variants scored against the reviewed games (`docs/bench.md`, `c2f/bench.py`):
    retrieval of earlier verdicts +25% net, ensemble of three +20% and half the spread, no
    photo +22%; adversarial fraud checker, policy rule sheet, Pro models, price
    decomposition all worse. Rejected: gpt-5.6-luna (prices services right but goods 2x,
    13 to 35 s).
19. **Betterment is covered at the standard grade, not excluded.** Game 1 paid the premium
    skirting (fair at 98) and rejected the natural stone floor at 678 (7.1.8(d)). Prompt
    changed accordingly; the keyword cap for "premium/upgrade" was removed before shipping.
20. **Calibration uses both t bounds and shifts in either direction.** Game 4 showed goods
    priced above t (TV fraud at 546 with t < 530, speaker fraud at 358 with t < 335) which
    the old lower-bound-only, non-negative shift could not see. Residual = log of the
    geometric midpoint of [t_lo, t_hi) over our median; fraud verdicts on items flagged as
    ancillary or with t_hi <= 50 are coverage errors and stay out of the price fit. Sigma
    floor capped at SIGMA_MAX.
21. **Items with a dash as quantity parse as quantity 0** instead of failing into the LLM
    extraction, which dropped a position once. Every such item so far was unpaid; the cap
    treats them as not claimed.
22. **Uncovered items are charged, not zeroed.** `t = 0`, so the charge is fraud, but
    rejected fraud costs the issuer nothing, and a fifth of the field pays. First shipped as
    a flat 130 EUR; replaced by decision 24, which scales the charge with the item.
23. **The benchmark settles fraud income instead of scoring it 0.** Scoring every charge
    above `t` as worthless made the benchmark blind to the channel the leader lives on
    (error404 earned 8746 from fraud in game 4 against 6880 from fair charges) and it was
    the reason the live rule submitted 0 on every uncovered item. Two further leaks closed
    at the same time: 12 of 61 reviewed items were never charged high enough to be rejected,
    so they had no upper bound and credited half the income for any charge, however large
    (now `t_hi = t_lo * 1.775`, the geometric mean of the observed ratios, with log-linear
    interpolation between the bounds instead of a flat one half); and items nobody was ever
    paid for now count as uncovered rather than unknown. Before the fix every parameter that
    raised the charge scored better, which is how a broken objective looks.
24. **The fitted field model informs the charge, it does not scale it** (`c2f/accept.py`).
    A share `q` of reviewers has a limit that clears the item's plausible value:
    `P(a fraud charge a is paid) = q * Phi((bias - log(a / m)) / sd)`, `m` the field's own
    price level for the item, fitted by maximum likelihood over all 199 fraud charges of all
    teams. Games 1 to 6 give `q = 0.32, bias = +0.40, sd = 0.96`: 21% of reviewers pay a
    charge at the price level, 5% pay four times it. A constant rate fits 48 log likelihood
    units worse and would reward arbitrarily large charges. It is what justifies charging an
    uncovered item at all, and it is what the benchmark settles fraud income with.

    A gate-free mixture rule (`income(a) = a [S(a) + (1 - S(a)) r(a)]`, no constant, the
    charge scaled to our own median) scored +35% on the raw estimates and was shipped for
    game 8. It is worse in production and was rolled back the same hour: the calibration
    shift has already moved the median, so scaling the charge to it stacks two aggressive
    adjustments. Counterfactual on game 8's own estimates, settled against game 8's truth:
    flat 130 nets 17814, the mixture 7754, because 19 of 39 charges crossed `t` instead of
    11 and the fair total fell from 2280 to 2036. Live it cost about 5700 net in game 8
    (rank 6 of 17). Shipped rule: unchanged gate at `p_covered` 0.5, flat 130 below it,
    fair-only Myerson pricing above it.
25. **Benchmark variants under production conditions, not raw.** The sweep that produced the
    mixture ran on raw estimates while `run.py` prices calibrated ones. Under calibration the
    ranking of the covered branch inverts. Every pricing sweep from now on applies
    `calibrate.calibration(exclude_game=gid)` first, the way `--calibrated` already does.

26. **Coverage recalibration was measured and dropped.** `p_covered = 0` is right 90% of the
    time and `p_covered = 1` is right 92%, so the model is overconfident at both ends, but
    mapping the raw value onto the observed rate changes net by -0.5%: the charge rule is
    flat in `p_covered` near 0 and the limit gate at 2/3 is far from both ends. Left out.
27. **The acceptance limit is the 1/3 quantile of our measured accuracy, not a Bayes update on
    the opponent's charge.** Review losses over games 1 to 8 were 28243 EUR, against 30696 for
    submitting `b = 0` on everything: the reviewing was worth less than blanket rejection. Two
    causes, both in the old `limit`. The opponent charge model was fitted on our own paid
    transactions only (`fit.py` skipped `amount <= 0`, which is exactly every fraud charge that
    got rejected), so `charge_bias` came out at -0.86 where the uncensored mean over all 322
    incoming charges is +0.07; and the conjugate form divides that bias by `1 - w`, so `b` rose
    to 1.0 to 1.16x the calibrated median and rose further as sigma grew. With the service shift
    of +0.51 on top, `b` sat near twice the raw median (game 5 item 7: median 400, `b` 772,
    `t < 180`, five fraud charges paid).

    Now `log b = log median - spread * Phi^-1((2/3) / p_covered)`, where `spread` is the rms of
    `log(t / median)` over every reviewed item: 0.76 over games 1 to 8, against a reported sigma
    of 0.4 to 0.5. Leave-one-game-out that is 25693 EUR of losses, 2550 better than what we
    submitted and 5000 better than rejecting everything. `c2f/fit.py` and the opponent charge
    model are deleted; `Opponents` survives only for the charge rule's limit mixture.

    The spread is capped at `SIGMA_MAX` before it floors the estimate's own sigma, because the
    charge grid is fragile at wide sigma: raising the floor from 0.5 to 0.76 costs about 18k of
    income over eight games while saving 2.7k of cost. The limit gets the uncapped value.

## 2026-08-22, prediction experiments

28. **Monte Carlo pricing and a two-state HMM are opt-in until benchmarked on reviewed
    games.** The Monte Carlo policy directly optimizes the game payoff over deterministic
    Sobol draws of coverage, fair value and opponent behavior, including the uncovered
    point mass that the analytic limit rule omits. The HMM forecasts persistent conservative
    and aggressive field regimes from per-game opponent fits. The live defaults remain the
    proven analytic and pooled policies; both experiments fall back safely with sparse data.

29. **The simulator gives every team its own RNG stream and a graded coverage belief.** With
    one shared stream in field order, a team's slot was worth several net points, so the first
    Monte Carlo comparison measured position rather than policy. And `p_covered` was only ever
    0 or 1, which is the one case in which the two pricing policies agree, so the harness could
    not see the difference it was being used to judge. Streams are now keyed by team name and
    coverage beliefs are calibrated posteriors. Rejected: keeping the old harness and adding a
    separate coverage experiment, which would leave two benchmarks disagreeing.

30. **The HMM forecast declines rather than extrapolating from one game.** Six observations
    cannot support two states; an outlier game became a regime whose transition row was still
    the symmetric prior, so the forecast averaged towards it (2.55 from seven games at 0.1 and
    one at 5.0). `forecast` returns None below two expected games per state and `fit_hmm` keeps
    the pooled fit. Rejected: clamping the forecast to the observed range, which hides that the
    two-regime story was never supported.

31. **Experiment switches are validated before the case starts.** `C2F_PRICING` was read after
    the LLM assessment, so a typo aborted the run mid-window with the budget already spent, and
    `C2F_OPPONENT_MODEL` was validated inside the opponent-fit `try`, where a typo silently fell
    back to default opponents instead of the working pooled fit. Both are now checked at the top
    of `run_case`, and the run record logs the model actually used rather than the request.
    Superseded in part by decision 27: the live run no longer fits opponents at all, so
    `C2F_OPPONENT_MODEL` and `fit.py` are offline research tooling, exercised by the simulator
    and the tests but not by the case pipeline.

## 2026-08-22, game 10

32. **Valuables are priced at the tier the description implies, never discounted on a guess.**
    Game 10: an "expensive watch" taken in an armed robbery was assessed at 1200 to 1500 EUR
    (a generic watch, minus a betterment haircut under 7.1.9), then the goods calibration shift
    cut it to 1072. The field settled `t >= 7225`. Charge 1261 and limit 980 cost about 19.5k in
    penalties on nine fair charges plus the lost income, the whole gap to the leader. The
    assessment prompt now reads qualifiers ("expensive", "luxury", "designer") as the price
    signal, pays the replacement value of what was lost, and does not apply betterment,
    depreciation or unstated sub-limits to a value it invented. `data/prices.csv` gets a
    `wertsachen` block with standard, premium and luxury tiers so the model has an anchor to
    cite. Coverage was right on all six items; this was purely valuation.
33. **Calibration shifts use the median residual, not the mean.** Two goods items the field
    settled near zero (games 7 and 8, coverage misses in effect) pulled the mean goods shift to
    -0.26; the median is +0.02. Service moves from +0.15 to +0.22. Widening sigma instead was
    rejected: above `SIGMA_MAX` the charge grid bets on fraud income in the tail and charges
    more, not less (median 1000: sigma 0.5 gives 855, sigma 1.0 gives 1563).
34. **GPT-5.6 Luna is a fourth blind voice, not a verifier.** After game 17 (net -44k) the
    losses were median errors in both directions, not the limit rule: replaying all incoming
    charges against `b = k x median` gets worse for every k above 0.91. A verifier that sees
    the pricer's answer anchors on it, and two round trips break the latency budget. Luna
    answers the same prompt without the price table, in parallel, on a lean schema (one
    eight-word reason per item: output tokens made it 15 to 19 s, the lean schema takes 8 s
    at reasoning `none`). Voices still running at 15 s are dropped. Rejected: one pricer
    plus three sequential verifiers.
35. **Price table as low/high ranges, no median column.** Three Gemini calls with the full
    table agreed within 5% on 41 of 118 items and were wrong by more than 0.4 in log space
    on half of them (game 17: 82.8 m2 x 9 EUR = 745 three times, `t >= 1690`). Bench over
    17 games, leave-one-out calibrated: full table 139k, ranges 145k, no table 148k; with
    Luna 130k, 164k, 148k. Ranges plus Luna wins raw and calibrated. Rejected: dropping the
    table (loses the luxury tier on valuables, games 10 and 12).
36. **Aggregate voices by the median in log space, not the mean.** Four voices with one
    outlier (Luna on goods, a Gemini voice on an anchored m2 line) need a robust centre.
37. **Calibration shifts per trade x invoice unit, shrunk towards the trade shift.** Hourly
    lines are right (residual spread 0.2 around 0) while flat drying rates sit at +0.41,
    plumbing pieces at +0.42 and drying pieces at -0.43; the per-trade median averaged them
    to 0. Rejected: unit-rate prompting (the errors are in flat and piece amounts, not in
    hourly rates).
38. **Valuables without a stated value get `b = 4 x median` (capped by decision 54, removed by
    decision 58).**
    Games 10 and 12: t at 5x and
    3x our median, the 0.91 rule rejected nine fair charges each (19.5k and 6.6k). Over all
    reviewed valuables items accept-all would have cost 16k against 28k.
39. **The bench calibrates each variant on its own runs of the other games.** Residuals of
    the live prompt applied to a different prompt double count what that prompt already
    fixed (game 10 watch: +0.57 shift on top of a corrected 7000 median made the charge
    unresolvable).
## 2026-08-22, measured pricing

Everything below was decided by `c2f/backtest.py`, which settles a candidate `a` and `b`
against every charge the field actually sent and received over the reviewed games. One change
at a time, each measured against the shipped policy on its own. What was tested and left alone
matters as much as what changed.

40. **A settlement harness, and every pricing constant becomes an argmax of it.**
    `uv run python -m c2f.backtest`. Income is `n a [P(a <= t) + (1 - P(a <= t)) r(a)]` with
    `P(a <= t)` read off the `t_lo <= t < t_hi` bracket the field proved and `r(a)` the fitted
    share of reviewers that pays a fraud charge of that size; cost settles every incoming charge
    against `b`. Two rules keep it honest, both from getting it wrong before: the bounds use the
    other teams only, so a policy cannot raise its own yardstick, and an item nobody ever charged
    above is closed at `t_hi = 1.61 t_lo` instead of being credited half the income at any charge
    (decision 23). Baseline over 27 games: the policy shipped before this work nets -8507 and
    what we actually submitted nets -61812 (the two differ because the submitted numbers predate
    several of the rules now in `pricing.py`).
41. **Below the coverage gate the charge scales with the item, not a flat 175 (the 0.75 haircut
    is removed by decision 61).**
    `t = 0` there, so the charge is fraud by construction and costs nothing when rejected, and a
    flat amount is wasted on a 30 EUR item and leaves most of a 2000 EUR one behind. +36878 of
    income over the 100 reviewed items below the gate, better on 76 of them and worse on 21, and
    leave-one-game-out picks 0.75 in 23 of 27 folds. The flat 175 survives only where there is
    nothing to scale, an item the assessment priced at 0. Supersedes decisions 22 and 24.
42. **Above the gate, charge the calibrated median itself: `1.00 * median`, replacing the Myerson
    grid.** Myerson maximises fair income over a lognormal belief and is the right derivation on
    an input we do not have: at the spread our medians actually have (0.73) the revenue curve is
    flat across a wide band, and the LLM's own sigma moved neither decision. +8448 net over 27
    games, better in 15 games and worse in 8, median +899 per game, trimmed mean (dropping the two
    best and two worst games) +833 per game, and leave-one-game-out picks 1.00 in 22 of 27 folds.
    The single worst game is -20103, where two large items crossed `t`; scoring is total money and
    we are risk neutral, so the trimmed and median measures decide. The charge is now the whole
    of `c2f/pricing.charge`; the quadrature grid and the `Opponents` argument are gone.

    Consequence, deliberate: `limit`'s `max(base_limit, own_charge)` clause now binds on every
    covered item, so `b` lands at the median rather than at 0.91 of it. Worth 1458 EUR of cost.
    Rejecting a charge we would have sent ourselves was never defensible.
43. **The floor bid is 250 EUR, decoupled from `UNCOVERED_CHARGE`.** The two shared a constant and
    no longer share a meaning. Game 11 is the only round where the floor bid ever stood: over its
    22 items 250 EUR earns 27234 against 21536 for 175, on a plateau running to 500. One game of
    evidence, so the value sits at the low end of the plateau. The limit stays 0 because with no
    belief at all, rejecting everything costs 633025 against 902508 for accepting everything.

### Measured and deliberately not changed

44. **Per-trade and per-trade-x-unit calibration beats a single global shift, now that there are
    27 games.** On 15 games the global shift was better out of sample (leave-one-out rms 0.731
    against 0.749); on 27 it is worse by 8926 net. The split fits noise only while the groups are
    small. Decision 37 stands.
45. **The quantile limit rule stands; a flat multiple is worse.** `b = 0.65 * median` costs 6619
    more than the shipped rule and `b = 1.00 * median` gains 1458, inside the noise of a curve
    that spans 3% of total cost. The rule already sits at its optimum, which is why this work went
    to the income side: our costs are the lowest in the field and our income is the lowest of the
    top five.
46. **The valuables `4 x median` limit is worth 25654 EUR (superseded by decision 58).**
    Dropping it to 1x costs that much;
    raising it to 6x changes nothing, so 4x already accepts everything the field sends on those
    items. Decision 38 confirmed.
47. **Raising the charge coverage gate from 0.5 to 0.7 looked like +5385 and was rejected.**
    Leave-one-game-out picked 0.7 in 26 of 27 folds, which is what a real effect looks like, but
    only 10 items sit in the disputed band and the whole gain is two of them straddling a bracket
    boundary in games 8 and 24. Folds are not independent when a handful of items drive the
    result. The gate stays at 0.5.
48. **The uninsured-whole-case rule is neutral (+139) and stays.** So does the `b >= a` clamp,
    which is worth +1458 at the new charge and 0 at the old one.

### How much of this is real

49. **The headline "+41831 over 27 games" is in-sample and roughly twice the honest number.**
    Three checks, in increasing severity:
    - *Sensitivity to the fraud channel.* 60% of the income gain flows through `r(a)`, the fitted
      share of reviewers that pays a charge above `t`. Setting `q = 0` (nobody ever pays fraud)
      still leaves the new rule ahead of the old by 16169, and the advantage grows as the field
      loosens. The change is not a bet on sloppy reviewers.
    - *Blocked split.* Constants chosen on games 1 to 17 and frozen score **-34907** on games 18
      to 27, against **-31258** for the shipped Myerson rule. On a genuinely held-out block, a
      frozen constant loses. Leave-one-game-out hid this: dropping one game of 27 barely moves
      the fit, so LOO stability (22 of 27 folds) says much less than it appears to.
    - *Expanding window, which is what production actually does.* Retuning from the games played
      so far before each round: **-63815 against -84137 for the shipped rule, +20322 over 19
      games**, better in 12 and worse in 5. That is the number to plan with, about half the
      in-sample figure.

    Two consequences. The constants are not set-and-forget: `c2f/backtest.py` has to be re-run as
    games accumulate, and the optima do move (games 1 to 17 want 1.05/0.65, games 18 to 27 want
    0.85/1.00). And the harness measures *relative* policy differences, not money: its replay of
    what we submitted reads -61812 where the leaderboard read +6267 at the time, because it only
    credits income where the field proved a bracket. Deltas are directional; euros are not.
50. **The worst case is one game at -22014 (game 24).** Charging at the median rather than under
    it costs most when the estimator is badly wrong on an expensive item: game 24 item 3 had a
    median of 1100 against a bracket of 240 to 1384. Inherent to the rule and bounded, but it is
    where the variance lives.
51. **Every pricing decision here is about 5% of the gap to an oracle that knows `t`** (33324
    against 764543 over the reviewed games). The estimator is still the whole game; decisions 35
    to 37 moved more than this PR does.

### Found in review

52. **The coverage gate is read before the stated value, and the ordering is now pinned by a
    test.** Rewriting `charge` had quietly moved the stated-value branch above the gate, so an
    item we believed was probably uncovered would have been charged its stated value: 900 EUR on
    a median of 100, where the old rule sent 175 and the new one intends 75. No reviewed item
    carries both a stated value and coverage doubt, so the harness could not have caught it and
    none of the measured numbers move. A stated value says what `t` is *given* coverage; below
    the gate we believe `t = 0` whatever the papers say, so the fraud bet belongs at our own
    price level, not nine times it.
53. **One field model, not two.** `c2f/backtest.py` first shipped its own copy of the maximum
    likelihood fit that `c2f/accept.py` already had, identical down to the optimiser starts and
    numerically indistinguishable. It now calls `accept.fit`, and both read the log through
    `accept.games_path()`, resolved per call so a session that starts before `review_finished()`
    writes `out/games.jsonl` cannot pin itself to the stale committed one. 67 lines removed and
    every settled number unchanged, which is what made the duplication safe to delete.

54. **Cap every unstated acceptance limit at 3000 EUR (superseded by decision 58).** Exact
    replay through game 31 saves
    48,274.57 EUR with no observed added cost, entirely by containing game 27. Games 1 to 20
    selected a nearby 2500 EUR cap, which saved 45,396.88 EUR on games 21 to 31. Documented
    stated values remain exempt. Multi-scenario pricing and interval-censored calibration
    were implemented for replay but not promoted because both regressed out of sample. The
    3000 EUR choice itself is retrospective; only the 2500 EUR training choice has a genuine
    later block. Removing game 27 reduces the exact gain to zero. `b` is a threshold for each
    opponent charge, not an aggregate spend cap, so several smaller fraud charges can still
    create much larger loss. The invariant is reapplied after every optional post-processor.
55. **Retune charge constants only for a material gain, not every moving argmax.** Through
    game 31 the covered-charge sweep prefers 1.05 x median by 2699 EUR over the shipped 1.00,
    but the late block is 2666 EUR worse and the nearby optimum already moved from 0.95 after
    one game. The constant stays at 1.00. The regression test now requires a 5000 EUR gain,
    matching the materiality standard that rejected the concentrated coverage-gate result in
    decision 47.

56. **Delete the research tooling that real games superseded, and everything only it used.**
    Half the Python in the repo was analysis that had already produced its answer or had been
    measured and rejected, and none of it was reachable from `c2f/run.py`. Removed: the
    synthetic tournament (`simulate.py`, `strategies.py`), the fitted opponent model and its
    regime forecaster (`fit.py`, `hmm.py`) together with the `Opponents` model, the Monte
    Carlo pricer (`monte_carlo.py`), the assessment bench (`bench.py`, `variants.py`), the
    walk-forward policy lab (`policy_lab.py`, `risk.py`), the robust-strategy replay
    (`strategy_backtest.py`) and with it the interval-censored calibration and multi-scenario
    values that decision 54 had already rejected, the synthetic accuracy test
    (`evaluate.py`), and the bucket market-consensus estimator, whose own module docstring
    said not to train or tune from its output. Their docs went too (`bench.md`,
    `strategy-backtest.md`, `predictions.md`, `eval_pipeline_handover.md`), so older entries
    above may link to files that no longer exist; the conclusions worth keeping moved into
    `docs/math.md` section 5 and this log.

    Two of the switches this removed were already dead: nothing had read `C2F_PRICING` or
    `C2F_OPPONENT_MODEL` since the pricing rewrite, so the README documented modes the code
    could not enter.

    What stayed is what a live game still uses: the submission pipeline, `backtest.py` and
    `accept.py` (which select and guard the charge constants and must be re-run as games
    accumulate, decision 49), `review.py`, `calibrate.py`, `scoreboard.py`, `insights.py`,
    and the per-item submission log. 8,700 lines of Python became 4,231.

57. **One resolver for the game and run logs.** Six modules each carried their own copy of
    "out/ if it exists, else the committed data/ snapshot", and three of them resolved it at
    import time. That is the bug decision 53 fixed for `accept.py`, still live everywhere
    else: `run.py`'s play loop holds these modules for hours, and a session that started
    before `review_finished()` first wrote `out/games.jsonl` would have calibrated and
    prompted from the stale snapshot for the rest of the night. `c2f/paths.py` now resolves
    both logs per call and everything reads through it.

## 2026-08-23, policy cap

58. **One policy ceiling per line item replaces the valuables hacks.** The expert pays
    `t = min(fair value, ceiling)`, so the assessment now reports `cap_kind` (per-item
    sub-limit, agreed value, sum insured, other, none) and `cap_amount` beside the value, and
    the pricing reads them: a stated amount bounds charge and limit like a stated value; a
    ceiling without a number changes nothing, whatever its kind. `cap_kind` is logged all the
    same, as the evidence to read the first time a schedule amount is visible, and
    `agreed_value` documents the game-41 reading. Three rules go: the `4 x median`
    valuables limit (decisions 38 and 46), measured at -13.1k of reviewer cost over games 7
    to 42, all of it wrong accepts on lines that were not valuables (game 42 pos 15 painting
    restoration -2.5k, game 32 pos 4 TV set -2.2k, game 40 pos 13 painting return transport
    -1.8k); the flat 3000 EUR cap on every unstated limit (decision 54), which over the same
    games saved 24.3k in game 27, cost 26.7k in game 41 and touched no other item, net -2.5k,
    a coin flip between two kinds of the same case; and the prompt sentence that told the
    voices to ignore an unstated sub-limit, true for the value and wrong for the limit.

    The three cases are one template, an expensive watch taken in a robbery abroad. Game 10
    mentioned no schedule and paid the value (`t >= 7225`). Game 27 mentioned no schedule and
    settled at the sub-limit (`t` in [3000, 3022), "whatever the actual value of the item");
    our `b` of 65052 (4 x median) paid 48k of fraud. Game 41 declared the watch on a
    valuables schedule with a valuation certificate (`t` in [11131, 13417)); the voices said
    7500 to 9500, a stale calibration shift made it 13417 (fraud, 0 income), and the 3000 cap
    then rejected seven fair charges (26.7k of penalties). Game 44 is a fourth instance with
    no schedule mentioned and paid the value in full (`t >= 9361`); the flat cap cost 21.7k of
    penalties there. A 3000 EUR prior for an unstated per-item sub-limit was tried on this
    branch and dropped: the amounts live in the hidden schedule and differ per case (3000 in
    game 27, at least 7225 in game 10, at least 9361 in game 44), all four voices label the
    watch `per_item_sublimit` in games 10, 27 and 44 alike, so the prior would keep 24.3k in
    game 27 and cost 17.9k and 21.7k of penalties in games 10 and 44, and 71% of the charges
    between the sub-limit and the value were fair (15 of 21), above the 2/3 the reject rule
    needs. Only a stated amount binds.

    Backtest over the 46 reviewed games, walked forward: the shipped policy moves from net
    223110 to 291069, income unchanged (the old logs carry no cap fields, so only the two
    removed limit rules act): +62.6k in game 44 and +26.7k in game 41 from fair charges above
    3000 no longer rejected, -24.3k in game 27 and -9.4k in game 12 from the fraud the 4x
    limit and the flat cap had contained there, the rest under 5k. Dry runs on the case files:
    all four voices say `agreed_value` with no amount on game 41 (charge and limit 7746) and
    `per_item_sublimit` with no amount on games 10, 27 and 44 (game 27: charge and limit
    8500).

59. **Give each invoice line the expert's own earlier verdicts on that line.** The invoice
    generator reuses its wording: 406 of the 610 reviewed line items repeat a line an earlier
    case already carried, and the amount the expert accepts for a repeated line barely moves
    (median max/min of `t_lo` inside a repeated group: 1.14). The prompt was not using that.
    It carried the last 40 of 480 verdict lines, in game order, with no link to the item being
    priced, so in game 37 "Room dryer unit" was priced at 72 EUR off a per-day table row
    although the same expert had paid 359 and 408 for the identical line in games 25 and 35.

    `c2f/recall.py` attaches the three most similar earlier verdicts to each position, scaled
    by quantity only across compatible units, drawn only from games strictly older than the
    one being priced. Similarity is a Jaccard overlap of content words with digits stripped,
    cut at 0.7: below that the retrieved amount is worse than the voices' own guess (median
    |log| error 0.51 in the 0.5 to 0.7 band against 0.23 for the voices), above it far better
    (0.13). The threshold is flat between 0.6 and 0.8. Retrieval reaches 45% of all items and
    48% of the covered ones. Coverage never carries across claims; a prior rejection only
    bounds that earlier claim's threshold.

    Two things had to be right for it to pay. The invoice and its evidence belong at the END
    of the prompt, after the 57,000-character policy and the price table: the same evidence in
    the middle of the prompt lost 11,039 EUR against putting it last. And an amount only
    carries over on a service line, which is a rate the expert applies again. A goods line is
    worth what that particular object was worth, so a single earlier goods verdict is not a
    price list entry: 6 of 19 such matches are off by a factor of three or more, against 0 of
    14 where two verdicts agree. Shown the 3000 EUR that game 27 paid on the same wording,
    the voices priced game 41's "Compensation for robbery damage" at 3000 and the expert had
    paid the field 11131, worth -72197 in the replay on its own. A goods line seen once now
    states the earlier claim outcome and withholds the amount, and game 41 returns to 7500.

    Settled by `c2f/bench.py` over the 33 games whose case files are still on disk, rerunning
    all four voices per variant against the real field:

    | prompt | median &#124;log&#124; error | bias | >600 EUR | crossings | net |
    | --- | --- | --- | --- | --- | --- |
    | verdict tail, invoice in the middle | 0.236 | +0.068 | 0.231 | 67 | 305128 |
    | per-line verdicts, invoice last | 0.146 | +0.000 | 0.131 | 40 | 446206 |

    Better in 18 of 33 games, median +1263 per game, +109319 even without the best game, and
    the worst game is -6805. The bias going to zero is the second result: the calibration
    shifts exist to correct a bias the medians no longer have, which is the mechanism that
    cost game 41 about 120000 EUR when a shift fitted on an older prompt inflated a correct
    estimate.

    The bench settles without a calibration shift on purpose. The shift is fitted on the old
    prompt's residuals, so applying it to a new prompt's medians corrects an error that
    prompt no longer makes. Runs and reviews now carry an assessment version, and calibration
    only consumes reviews from the current version. The new prompt therefore starts with the
    default spread and learns its own spread from completed games.

60. **Stop shifting the median. Keep only the spread.** Replaying the retrieval prompt on 35
    games showed that every fitted level correction lost money at the shipped charge rule:

    | calibration applied to the retrieval prompt's medians | net |
    | --- | --- |
    | none | 440393 |
    | previous prompt's shifts | 314445 |
    | re-fitted kind, trade and unit shifts | 310994 |
    | re-fitted kind-only shifts | 314958 |
    | re-fitted kind shifts against `t_lo` | 375817 |

    The retrieved verdicts removed the bucket biases the shifts corrected while residual RMS
    stayed near 0.68. `Calibration` now leaves medians unchanged, retains the measured spread
    and sigma floor, and keeps trade normalisation for logs and reviewer feedback. Residuals
    remain isolated by assessment version and skip lines whose stated policy cap bound the
    observed threshold.

61. **Below the coverage gate, charge the median itself: the 0.75 haircut is gone.** `t = 0`
    there by assumption, so the charge is fraud by construction and a rejected fraud charge
    costs the issuer nothing. The haircut therefore buys nothing when the coverage call is
    right, and only deepens the loss when it is wrong, which it is on 29 of the 125 payable
    lines since game 55. Settled walk-forward with `c2f.backtest`: **+22215 over the current
    prompt's games**, and positive in every window tested (+21429 over games 55 to 75, +3800
    over 40 to 54, +14519 over 20 to 39). The optimum is interior and the curve is smooth
    around it: against this value 0.5x is -39164, 0.9x is -2542, 1.25x is -26129 and 1.5x is
    -52353. Item level it is 92 up against 6 down, so it is a rule and not a handful of items.
    Decision 41 keeps the part that still holds, that the charge scales with the item and the
    flat 175 survives only where there is nothing to scale. Measured in docs/reports/g075-post-game-54-review.md.

## 2026-08-23, the aggregator

62. **Pick the price from the voices that disagree, not from the median of four.** Three of the
    four voices are Gemini calls on the same prompt and the same price table, so the median of
    four is the geometric mean of the two middle Gemini values and the blind Luna call can only
    ever displace one of them downwards. Where the voices agree that costs nothing. Where they
    disagree it discards the only independent opinion, and on the lines we lose that opinion is
    the one the expert turns out to share: game 62 position 1 was priced 1,425 / 3,500 / 3,500 /
    13,000, we sent 3,500 and the expert paid at least 8,505. `c2f/assess.point_estimate` now
    escalates onto the geometric mean of the two highest voices when `max / min` reaches 1.4 on
    a line worth 600 EUR or more, or 2.0 below that, and trims a tightly agreeing cheap line
    (`max / min <= 1.2`, middle under 100 EUR, above the coverage gate) by 0.85.

    The asymmetry is the measured shrinkage: the geometric mean of `a / t_mid` over games 54 to
    78 runs 1.70 below 60 EUR, 0.80 in the 60 to 200 band, 0.79 from 200 to 600 and 0.52 above
    it. Expensive lines are where we are short, so they escalate on a smaller disagreement;
    agreement on a cheap line is agreement on a price-table row rather than on evidence, and the
    charge there sits above `t`. The trim is gated on coverage because below the gate `t = 0` by
    assumption, every charge is fraud by construction, and there is no threshold to stay under.
    Both thresholds sit on a flat plateau, 1.2 to 1.6 above the cutoff and 2.0 to 3.0 below it,
    and are stated at its middle rather than at a fitted optimum. The dispersion stays measured
    around the voices' own centre, not around the escalated point: it describes how far apart
    the voices are, which is what the limit rule needs.

    Settled walk-forward with `c2f.price_sweep` through `c2f.backtest`, on the shift-free games:
    **+69,133 over games 54 to 65, +22,110 over 66 to 78, +92,576 over 54 to 82**, with the
    estimator slope moving 0.79 to 0.86. With fraud income forced to zero the same three are
    +66,479, +20,377 and +88,181, so the result does not rest on the modelled part of the
    settlement.

    Three caveats, stated because the first draft of this entry overstated the result. The total
    is a tail: game 62 position 1 alone is 56% of it, and the honest out-of-sample figure is the
    +22,110 on the half of the window without that line, about +1,700 a game. The per-game median
    effect is 0, twelve games improve and the games it makes worse sum to about -7,400.
    Leave-one-game-out over 54 to 81 nets +90,544 and picks an escalating rule in 27 of 27 folds,
    so the direction is not in doubt and the magnitude is. And the shrinkage is not what
    separates us from the leader: above 600 EUR error404 sits at 0.54 against our 0.52. The real
    difference is single badly estimated lines, which is estimation accuracy rather than slope.

    Rejected alternatives, all settled the same way: a flat multiple at any level (1.25x settles
    -42,735 over games 54 to 75, 1.5x settles -133,928, the same finding as
    docs/reports/g043-charge-level-audit.md), the plain maximum of the voices, Luna alone, the
    Gemini median alone, and a power transform of the median, which reaches a slope of 0.87 to
    1.05 while losing between 31,000 and 137,000. Only a rule that fires selectively on
    disagreement gains. Analysis in docs/reports/g078-gap-to-rank-1.md, which proposed a uniform
    threshold of 2.0 to 3.0; the shipped rule splits it by line value, which the sweep preferred.

    `ASSESSMENT_VERSION` was deliberately not bumped. The aggregator changes the residual
    distribution the way a prompt change does, so in principle it starts a new calibration
    cohort. It is left alone because both calibration outputs are currently inert: the measured
    spread is capped before it reaches `b`, and sigma is floored to its own ceiling and read by
    nothing that decides. Bump it the moment either becomes live again.
