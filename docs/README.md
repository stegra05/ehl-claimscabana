# Documentation index

Which document answers which question.

## Start here

| Document | Answers |
| --- | --- |
| [challenge.md](challenge.md) | What is the game? Rules condensed, the payoff table and what follows from it. |
| [architecture.md](architecture.md) | How is the system built? System map, module inventory, one section per pipeline step, state layout, sharp edges. |
| [math.md](math.md) | Why these prices? Derivation of the `a` and `b` rules from the payoff table, with tables and the calibration plan. |

## Reference

| Document | Answers |
| --- | --- |
| [../GAME_DESCRIPTION.md](../GAME_DESCRIPTION.md) | The official rules text, unedited. |
| [API_HANDBOOK.md](API_HANDBOOK.md) | Endpoints, authentication and payload shapes of the tournament API. |
| [research.md](research.md) | What exists elsewhere and what we reuse: leaderboard API, price sources, domain rules, extraction and calibration references. |
| [quantco-claim-to-fame-slides.pdf](quantco-claim-to-fame-slides.pdf) | The challenge as the organisers presented it. |

## Record of the work

| Document | Answers |
| --- | --- |
| [decisions.md](decisions.md) | What did we decide, when, and why? Append-only, each entry names the rejected alternative. |
| [experiments.md](experiments.md) | What did we try? Every experiment with its harness, evidence tier and result, including those whose tooling has since been deleted. |
| [evaluation.md](evaluation.md) | What happened game by game, for games 1 to 17? The leaderboard reading and the change it triggered. Later games are in experiments.md §6 and reports/. |
| [reports/](reports/) | Deeper analyses, named by the game they were written after. Start with the index there. |
| [logs/](logs/) | Raw play logs, kept verbatim. |

The live authority for every number is `out/games.jsonl` and `out/runs.jsonl` on the machine
that played. The `data/*.jsonl` files are committed snapshots of those.
