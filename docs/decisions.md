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

## 2026-08-22, prediction experiments

22. **Monte Carlo pricing and a two-state HMM are opt-in until benchmarked on reviewed
    games.** The Monte Carlo policy directly optimizes the game payoff over deterministic
    Sobol draws of coverage, fair value and opponent behavior, including the uncovered
    point mass that the analytic limit rule omits. The HMM forecasts persistent conservative
    and aggressive field regimes from per-game opponent fits. The live defaults remain the
    proven analytic and pooled policies; both experiments fall back safely with sparse data.

23. **The simulator gives every team its own RNG stream and a graded coverage belief.** With
    one shared stream in field order, a team's slot was worth several net points, so the first
    Monte Carlo comparison measured position rather than policy. And `p_covered` was only ever
    0 or 1, which is the one case in which the two pricing policies agree, so the harness could
    not see the difference it was being used to judge. Streams are now keyed by team name and
    coverage beliefs are calibrated posteriors. Rejected: keeping the old harness and adding a
    separate coverage experiment, which would leave two benchmarks disagreeing.

24. **The HMM forecast declines rather than extrapolating from one game.** Six observations
    cannot support two states; an outlier game became a regime whose transition row was still
    the symmetric prior, so the forecast averaged towards it (2.55 from seven games at 0.1 and
    one at 5.0). `forecast` returns None below two expected games per state and `fit_hmm` keeps
    the pooled fit. Rejected: clamping the forecast to the observed range, which hides that the
    two-regime story was never supported.

25. **Experiment switches are validated before the case starts.** `C2F_PRICING` was read after
    the LLM assessment, so a typo aborted the run mid-window with the budget already spent, and
    `C2F_OPPONENT_MODEL` was validated inside the opponent-fit `try`, where a typo silently fell
    back to default opponents instead of the working pooled fit. Both are now checked at the top
    of `run_case`, and the run record logs the model actually used rather than the request.
