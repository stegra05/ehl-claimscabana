# Codacabana: Claim to Fame

An autonomous claims adjudicator for QuantCo's **Claim to Fame**. A case is released as an
encrypted zip. Sixty seconds later we must have submitted, for every line item on an invoice,
a charge price `a` and the highest charge we would accept as reviewer, `b`. Every team plays
both sides against every other team, and the money is real in the scoring.

The system decrypts the case, parses the invoice, asks four blind LLM voices what each line is
worth, pulls the same expert's earlier verdicts on the same line out of the game log, prices,
and submits. Median time from key to submission across the 88 scored games: **6.8 seconds**,
slowest 25.9, against a 60 second window.

![Result view of the pitch dashboard](docs/images/dashboard-result.jpg)

## Where we stand

At game 88 of 100: **rank 1 of 17 teams, +576,022 EUR net** on 3.30 M invoiced, ahead of eyay
at +490,297 and error404 ai at +443,707. We passed both in the last ten games.
Live numbers: https://c2f.public.quantco.cloud/leaderboard/

Every claim in this repo about what a change was worth is settled against the money that
actually flowed, reconstructed per item from the public transaction log. The round-by-round
analyses are in [docs/reports/](docs/reports/).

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

The full structural reference, one section per box, is [docs/architecture.md](docs/architecture.md).
The derivation of the `a` and `b` rules is [docs/math.md](docs/math.md).

## Repo map

| Path | What is in it |
| --- | --- |
| `c2f/` | The whole system. One module per pipeline step, plus the offline harnesses. |
| `web/`, `c2f/web.py` | The pitch dashboard. Nothing on the clock depends on it. |
| `tests/` | 103 tests over parsing, pricing, calibration, review and the API client. |
| `scripts/` | `decrypt_cases.py` for bulk decryption, plus the agent hooks in `scripts/hooks/`. |
| `docs/` | Everything written down. Start at [docs/README.md](docs/README.md). |
| `samples/` | Three synthetic cases, committed, so the pipeline runs with no tournament key. |
| `data/` | Committed snapshots: the price table, and the game and run logs as of the last commit. |
| `state/` | The tracked item record written at submit time. |
| `cases/`, `out/` | Case material and live logs. Gitignored, never committed. |

Inside `c2f/`, on the clock: `run.py` (CLI and orchestrator), `api.py` (game API and
leaderboard reads), `case.py` (decrypt and load), `invoice.py` and `extract.py` (line items),
`recall.py` (earlier verdicts for this line), `assess.py` (the four voices), `llm.py` (one
structured call, Gemini then OpenAI), `calibrate.py` (sigma floor), `pricing.py` (`a` and `b`),
`plugins.py` and `reviewer_feedback.py` (opt-in post-processors), `models.py`, `paths.py`,
`ui.py`, `eval_ingest.py`. Between games: `review.py`, `scoreboard.py`, `eval_client.py`.
Offline: `accept.py`, `backtest.py`, `price_sweep.py`, `bench.py`, `insights.py`, `web.py`.

## Running it

Python 3.12+, managed with [uv](https://docs.astral.sh/uv/).

```bash
uv sync                                  # install deps incl. dev tools
cp .env.example .env                     # fill in TEAM_API_KEY and GEMINI_API_KEY
brew install p7zip                       # 7z for the encrypted case zips
# unzip the shared "[PUBLIC] EHL Cases" folder into cases/ (gitignored)
git config core.hooksPath .githooks      # once: secret scan + ruff on commit, no push to main
uv run pytest -q
uv run ruff check . && uv run ruff format .
```

```bash
uv run python -m c2f.run sample samples/car_glass   # synthetic case, no API
uv run python -m c2f.run case 0 --dry        # test game: key, decrypt, extract, assess, price, no submit
uv run python -m c2f.run case 0              # same, then auto-submit
uv run python -m c2f.run play                # live loop over all scheduled games, auto-submit
uv run python -m c2f.run override 7 3 120 150   # human override for game 7, POS 3, resubmits
uv run python -m c2f.backtest                # settle the shipped policy against every game played
uv run python -m c2f.price_sweep             # sweep price-selection rules, money and slope
uv run python -m c2f.bench                   # A/B an assessment prompt against a played game
uv run python -m c2f.scoreboard              # where the money went, and what our limit cost
uv run python -m c2f.review [game_id]        # rebuild verdicts and t bounds for a finished game
uv run python -m c2f.insights                # tokens and latency per model, from the run log
```

Configuration: `C2F_MODEL` picks the model (default `gemini-3.7-flash`, thinking level low, key
`GEMINI_API_KEY`); the Luna voice and the fallback use `OPENAI_KEY`. `C2F_TEAM` is our
leaderboard name and is what enables post-game review, calibration and the dashboard's
team-scoped panels. `C2F_PLUGINS` enables the opt-in post-processors.

Optional post-processors leave the production pricing rule unchanged unless explicitly enabled:

```bash
C2F_PLUGINS=adaptive-review uv run python -m c2f.run play
```

`adaptive-review` changes only `b`. A 3% scout may act after one rejection-dominated game;
the full response waits for two consecutive games and at least three recent observations in
the item's own trade, keyed on the `c2f.calibrate` trade buckets. It leaves coverage at or
below `2/3` untouched, changes only baseline limits from EUR 200 to EUR 500, caps the full
relative uplift at `2.5x`, and caps the full absolute increase at EUR 500 per item. Every
activation and no-op decision is written to `out/runs.jsonl` under `plugins`. It never changes
charges, and if the controller raises, the submission is left exactly as it stood before it
ran, with the exception type recorded under `plugins.errors`.

## Pitch dashboard

`web/` is the demo frontend. It serves no other purpose and nothing in the case pipeline
depends on it.

```bash
uv run uvicorn c2f.web:app --port 8000
```

Three views. **Result**: live KPIs and the income against costs balance. **Case file**: a
played case as an annotated invoice, with the clause behind every coverage call and the sixty
second clock. **Decision engine**: the pipeline as a graph, where uploading a policy, a loss
report, an invoice and a photo lights up every component with its own interim result as it
runs.

![Decision engine view: the pipeline as a graph](docs/images/dashboard-pipeline.png)

Notes:

- The leaderboard API sends no CORS headers, so the browser cannot call it directly.
  `c2f/web.py` proxies it, caches for five seconds and keeps the last good response in
  `out/web_cache.json`. If the network dies mid-pitch the page serves cached numbers with a
  staleness stamp.
- Case documents are never committed. `web/fixtures/*.json` holds only our own outputs and
  points at a folder under `cases/`; the policy text and invoice renders are read from disk at
  request time and simply do not appear if that folder is absent.
- "Run this case now" runs the real pipeline (parse, assess, calibrate, price, no submission).
  It needs a model key in `.env` and disables itself with an explanation when there is none.
  The graph draws one node per voice and runs the three Gemini prompts, leaving out the fourth,
  Luna; the live pipeline in `c2f/run.py` is the one that submits, and it runs all four.
- Model keys: `GEMINI_API_KEY` takes the Gemini path. Without it every call goes straight to
  `gpt-5.6-luna`, reading the OpenAI key from `OPENAI_KEY`, `OPEN_AI_API_KEY` or
  `OPENAI_API_KEY`, whichever the machine already has.
- "Load a case folder" on the Decision engine takes any case folder off disk and fills all four
  inputs from it: `policy*.txt`, `description*.txt`, the PDF and the first photo, skipping the
  `_pages` renders. Individual files can still be chosen or dropped one at a time.

## Documentation

[docs/README.md](docs/README.md) is the index and says which document answers which question.
The short version:

- [docs/challenge.md](docs/challenge.md): the rules condensed, and what follows from the payoff table
- [docs/architecture.md](docs/architecture.md): the structural reference
- [docs/math.md](docs/math.md): the derivation of the `a` and `b` rules
- [docs/decisions.md](docs/decisions.md): every decision, with the alternative it rejected
- [docs/experiments.md](docs/experiments.md): every experiment, with its harness and result
- [docs/evaluation.md](docs/evaluation.md): the game-by-game record
- [docs/reports/](docs/reports/): the deeper analyses, named by the game they were written after
- [GAME_DESCRIPTION.md](GAME_DESCRIPTION.md): the official rules text

## The event

Munich stop of the European Hackathon League, 22 to 23 August 2026.
https://tum-ai.notion.site/Welcome-to-the-Munich-EHL-Hackathon-3b47306bfd6280d2b106ed6e0767255a

Team: Steffen Grabert (lead), Julian Fritz, João Zuffo, Louis Heinrich.

Submission deadline Sunday 12:00, judging 12:30, finals 14:15. Discord is the central
communication channel of the event. Submissions are only accepted if the repo uses Entire. Setup on `main`, once per machine:

```bash
curl -fsSL https://entire.io/install.sh | bash
entire enable
```

On the next commit, link the agent session context to the commit. Expected confirmation:
`[entire] Pushing 1 checkpoint ref(s) to origin... done`

## Working in this repo

- `main` is protected: no direct pushes, every change goes through a pull request, reviewed by
  one teammate. Branch naming `<firstname>/<topic>`, squash merge only, head branches deleted
  after merge. Keep PRs small.
- Rules for coding agents live in [AGENTS.md](AGENTS.md). Claude Code reads it via `CLAUDE.md`,
  Codex reads it directly. Both work after `uv sync` and the hooks command above.
- Git hooks in `.githooks/` (secret scan, ruff, no push to main) apply to humans and agents
  alike. Agent hooks in `scripts/hooks/`: Claude Code (`.claude/settings.json`) runs
  auto-format on edit, a force-push block and a lint check on stop; Codex (`.codex/hooks.json`)
  runs the force-push block and the lint check. Restart the agent session after changing hook
  config.
- Paste error output straight into your coding agent instead of building guard rails up front.
- Never commit secrets or case material. `.env` and `cases/` are gitignored and the pre-commit
  hook blocks them even if force-added.
