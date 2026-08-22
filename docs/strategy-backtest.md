# Robust strategy backtest through game 31

Run with:

```bash
uv run python -m c2f.strategy_backtest
```

## Method

- Replayed 31 settled games. Calibration for each expanding-window game used prior games only.
- Used games 1 to 20 as a fixed training block and games 21 to 31 as a second holdout.
- Reviewer cost is exact from every incoming charge and verdict.
- Counterfactual issuer income is not identifiable from the logs. Results therefore use a
  proven-fair lower bound and two illustrative fraud scales. The 0.2 and 0.4 scales imply
  about 10% and 20% acceptance at the value anchor, below the current fitted field rate of
  roughly 26%. They are sensitivity cases, not confidence bounds.
- Multi-scenario assessment is available for 91 items in 12 games with complete raw voices.
- Historical voices expose only `p_covered`, so factorized coverage probabilities cannot be
  honestly backtested without rerunning the old case documents.

## Results and decisions

| Rank | Candidate | Result | Decision |
| --- | --- | --- | --- |
| 1 | EUR 3,000 limit guard | Exact retrospective replay: +EUR 48,274.57. Expanding replay: +EUR 39,901.38. | Ship as a circuit breaker |
| 2 | Family-weighted value scenarios | Expanding replay: -EUR 16,358 to -EUR 26,048 in the 0.2 to 0.4 fraud-scale cases. | Do not activate |
| 3 | Interval-censored calibration | Expanding replay: -EUR 14,637 to -EUR 42,872. Fixed holdout: -EUR 15,690 to -EUR 16,569. | Do not activate |

The limit guard changes only unstated reviewer limits. Stated document values remain exempt,
but that exemption still depends on the assessment correctly identifying an exact document
value. The guard is reapplied after optional post-processors so a plugin cannot bypass it.

The EUR 3,000 figure was chosen after observing game 27. Its exact historical gain comes
entirely from that game and becomes zero if game 27 is removed. This is a circuit breaker
against one observed severe loss, not statistical evidence of a recurring expected-value
uplift. A synthetic expanding replay also found one possible EUR 8,373 downside game, while
the exact submitted-limit replay found no added historical cost.

The first 20 games selected a nearby EUR 2,500 cap before the later block. That genuinely
held-out choice gained EUR 45,396.88 in games 21 to 31. EUR 3,000 gained EUR 48,274.57 on the
same block, but that number is post-hoc because EUR 3,000 was not the training-selected cap.

`b = 3000` is an acceptance threshold for each incoming charge, not a total spend cap. With
16 opponents, several fraud charges below EUR 3,000 can still create much more than EUR 3,000
of loss on one item. The guard did not change game 29 for exactly this reason. It only blocks
individual charges above the threshold.

The combined experimental strategy sometimes finishes positive because the game 27 circuit
breaker masks losses elsewhere. Under the illustrative nonzero fraud sensitivities its median
change is negative and its worst modeled game is about -EUR 29,000, so the scenario and
censored components are not promoted. The factorized coverage proposal is also not active:
historical outputs do not contain its component probabilities, and no live or rerun evidence
exists for it.

No completed game has exercised the EUR 3,000 guard in a live submission, and this branch is
not merged. The evidence above is replay evidence only.
