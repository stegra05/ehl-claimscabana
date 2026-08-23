# Reports

Analyses written during the tournament, each one a snapshot of what the data said at that
moment. The file name carries the game number they were written after, so the directory reads
in chronological order. Numbers inside a report are the numbers of its round: a claim from
`g039` may have been superseded by `g078`. Later reports say so where it matters.

| Report | Written after | Standing then | Question it answers |
| --- | --- | --- | --- |
| [g028-core-model-and-strategy.md](g028-core-model-and-strategy.md) | game 28 | mid field | What the core model does, and which changes moved the money in the first 28 games. |
| [g039-eyay-vs-codacabana.md](g039-eyay-vs-codacabana.md) | game 39 | rank 4, +2,496 | How the leader earns more than us, reconstructed charge by charge from the public transactions. |
| [g043-charge-level-audit.md](g043-charge-level-audit.md) | game 43 | rank 6, -71,051 | Audit of the charge rule after two losing games. Concludes flat level changes lose at every multiple. |
| [g075-post-game-54-review.md](g075-post-game-54-review.md) | game 75 | rank 3, +146,696 | What the game-54 pipeline change bought, measured over the 21 games since. |
| [g078-gap-to-rank-1.md](g078-gap-to-rank-1.md) | game 78 | rank 3, +196,025 | What separates us from the two teams above, and what is worth doing in the games left. |

Raw play logs live in [../logs/](../logs/). The live authority for every number is
`out/games.jsonl` and `out/runs.jsonl`, rebuilt by `uv run python -m c2f.review`.
