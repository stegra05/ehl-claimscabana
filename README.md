# Codacabana: Claim to Fame

An autonomous claims adjudicator for QuantCo's **Claim to Fame**. A case arrives as an
encrypted zip. Sixty seconds later we must have submitted, for every line item on an invoice, a
charge price `a` and the highest charge we would accept as reviewer, `b`. Every team plays both
sides against every other team.

It decrypts the case, parses the invoice, asks four blind LLM voices what each line is worth,
pulls the same expert's earlier verdicts on that line out of the game log, prices, and submits.
Median time from key to submission across 121 runs: **7.6 seconds**.

**Start here: [`docs/approach.pdf`](docs/approach.pdf).** Two pages. Page 1 is how we read the game,
the belief the four agents produce, and the three decisions that moved the most money. Page 2 is
bullet points on what made us successful, split into team side and technical side, plus an honest
list of where we did not succeed.

![Result view of the pitch dashboard](docs/images/dashboard-result.jpg)

## Where we stand

At game 97 of 100: **rank 1 of 17 teams, +848,081 EUR net** on 4.08 M invoiced, ahead of eyay
at +710,048 ([live](https://c2f.public.quantco.cloud/leaderboard/)). Every claim in
this repo about what a change was worth is settled against the money that actually flowed,
reconstructed per item from the public transaction log.

## How it works

```mermaid
flowchart LR
    subgraph clock["inside the 60 second window"]
        direction LR
        K["key<br/><i>api.py</i>"] --> D["7z decrypt<br/><i>case.py</i>"]
        D --> X["parse the ITEMS table<br/><i>invoice.py, extract.py</i>"]
        X --> PROV["provisional submission<br/>250 / 0 per item"]
        X --> A["four blind voices<br/><i>assess.py, llm.py</i>"]
        R["earlier verdicts on<br/>this same line<br/><i>recall.py</i>"] --> A
        P[("data/prices.csv")] --> A
        A --> AGG["aggregate, keyword caps<br/><i>assess.py</i>"]
        AGG --> CAL["floor sigma<br/><i>calibrate.py</i>"]
        CAL --> PR["charge a, limit b<br/><i>pricing.py</i>"]
        PR --> S["final submission<br/><i>api.py</i>"]
    end
    S --> REV["reconstruct verdicts and t bounds<br/><i>review.py</i>"]
    REV --> G[("out/games.jsonl")]
    G --> CAL
    G --> BT["backtest.py, price_sweep.py,<br/>bench.py, scoreboard.py"]
    BT -.->|"constants, prompts"| PR
```

Three properties hold the design together.

- **The provisional submission goes out the moment the invoice is parsed.** A failure anywhere
  downstream then costs the difference between a rough price and a good one, never everything.
- **Nothing is believed that the field has not confirmed.** `review.py` turns the public
  transaction log back into per-item verdicts and bounds on the secret fair value `t`, and
  every constant in `pricing.py` was chosen by settling candidates against those.
- **The reviewer role is priced from the same belief as the issuer role.** One estimate per
  line, two decisions off it.

Structure in [docs/architecture.md](docs/architecture.md), derivations in
[docs/math.md](docs/math.md).

## Repo map

| Path | What is in it |
| --- | --- |
| `c2f/` | The whole system. One module per pipeline step, plus the offline harnesses. |
| `web/`, `c2f/web.py` | The pitch dashboard. Nothing on the clock depends on it. |
| `tests/` | 103 tests over parsing, pricing, calibration, review and the API client. |
| `scripts/` | Bulk case decryption, plus the agent hooks in `scripts/hooks/`. |
| `docs/` | Everything written down. Start at [docs/README.md](docs/README.md). |
| `samples/` | Three synthetic cases, so the pipeline runs with no tournament key. |
| `data/` | Committed snapshots of the price table and the game and run logs. |
| `state/` | The tracked item record written at submit time. |
| `cases/`, `out/` | Case material and live logs. Gitignored, never committed. |

## Running it

Python 3.12+, managed with [uv](https://docs.astral.sh/uv/).

```bash
uv sync                                  # install deps incl. dev tools
cp .env.example .env                     # fill in the three keys it lists
brew install p7zip                       # 7z for the encrypted case zips
# unzip the shared "[PUBLIC] EHL Cases" folder into cases/ (gitignored)
git config core.hooksPath .githooks      # secret scan + ruff on commit, no push to main
uv run pytest -q && uv run ruff check .
```

```bash
uv run python -m c2f.run sample samples/car_glass   # synthetic case, no tournament key
uv run python -m c2f.run case 0 --dry        # test game, everything but the submission
uv run python -m c2f.run play                # live loop over all scheduled games, auto-submit
uv run python -m c2f.run override 7 3 120 150   # human override for game 7, POS 3, resubmits
uv run python -m c2f.backtest                # settle the shipped policy against every game played
uv run python -m c2f.price_sweep             # sweep price-selection rules, money and slope
uv run python -m c2f.bench                   # A/B an assessment prompt against a played game
uv run python -m c2f.scoreboard              # where the money went, and what our limit cost
uv run python -m c2f.review [game_id]        # rebuild verdicts and t bounds for a finished game
uv run python -m c2f.insights                # tokens and latency per model, from the run log
```

`C2F_TEAM` is our leaderboard name and is what enables review, calibration and the dashboard's
team panels. `C2F_MODEL` picks the model (default `gemini-3.7-flash`; the Luna voice and the
fallback use `OPENAI_KEY`). `C2F_PLUGINS=adaptive-review` enables the one optional
post-processor: a bounded controller that raises `b` on mid-range items after repeated
rejection-dominated games, and never touches `a` (architecture.md §8).

## Pitch dashboard

`web/` is the demo frontend, and nothing in the case pipeline depends on it.

```bash
uv run uvicorn c2f.web:app --port 8000
```

Three views. **Result**: live KPIs and the income against costs balance. **Case file**: a
played case as an annotated invoice, with the clause behind every coverage call. **Decision
engine**: the pipeline as a graph, where uploading a policy, a loss report, an invoice and a
photo lights up every component with its own interim result as it runs.

![Decision engine view: the pipeline as a graph](docs/images/dashboard-pipeline.png)

`c2f/web.py` proxies the leaderboard, which sends no CORS headers, and serves its last good
response with a staleness stamp if the network dies mid-pitch. Case documents are never
committed: the fixtures hold only our own outputs and read the case folder off disk.

## Documentation

[docs/README.md](docs/README.md) is the full index.

- [challenge.md](docs/challenge.md): the rules, and what follows from the payoff table
- [architecture.md](docs/architecture.md): the structural reference
- [math.md](docs/math.md): the derivation of the `a` and `b` rules
- [decisions.md](docs/decisions.md): every decision, with the alternative it rejected
- [experiments.md](docs/experiments.md): every experiment, with its harness and result
- [reports/](docs/reports/): the analyses, named by the game they were written after

## The team

Munich stop of the European Hackathon League, 22 to 23 August 2026. Steffen Grabert (lead),
Julian Fritz, João Zuffo, Louis Heinrich.

[AGENTS.md](AGENTS.md) holds the rules for humans and coding agents alike: pull requests only,
one review, `<firstname>/<topic>` branches, no secrets and no case material. Submissions
require [Entire](https://entire.io), enabled once per machine with
`curl -fsSL https://entire.io/install.sh | bash && entire enable`.
