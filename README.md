# EHL Hackathon Munich 2026

Team repo for the Munich stop of the European Hackathon League, 22–23 August 2026.
https://tum-ai.notion.site/Welcome-to-the-Munich-EHL-Hackathon-3b47306bfd6280d2b106ed6e0767255a

## Team

- Steffen Grabert (Lead)
- Julian Fritz
- João Zuffo
- Louis Heinrich

## Challenge

QuantCo **Claim to Fame**: set a charge price `a` and an acceptance limit `b` per invoice line item, one minute per case, matched against every other team in both roles.

- [docs/challenge.md](docs/challenge.md): rules condensed, what follows from the payoff table, open questions
- [docs/architecture.md](docs/architecture.md): pipeline architecture with diagrams per step
- [docs/decisions.md](docs/decisions.md): decision log with reasons
- [docs/math.md](docs/math.md): derivation of the `a`/`b` rules, tables, simulation, calibration plan
- [docs/research.md](docs/research.md): leaderboard API, price sources, domain rules, extraction and LLM calibration references
- [docs/evaluation.md](docs/evaluation.md): game-by-game evaluation timeline and what we changed
- [docs/predictions.md](docs/predictions.md): failure analysis, Monte Carlo and HMM experiments
- [docs/GAME_DESCRIPTION.md](docs/GAME_DESCRIPTION.md): official rules
- Leaderboard: https://c2f.public.quantco.cloud/leaderboard/

## Key times

- Sat 13:00–13:30: Technical onboarding (repo setup, tooling)
- **Sun 12:00: submission deadline** (submit as often as you want before that)
- Sun 12:30: Judging round 1, finals 14:15

## Entire (mandatory for submission)

Submissions are only accepted if the repo uses Entire. Setup on `main`, once per machine:

```bash
curl -fsSL https://entire.io/install.sh | bash
entire enable
```

On the next commit, link the agent session context to the commit. Expected confirmation:
`[entire] Pushing 1 checkpoint ref(s) to origin... done`

## Running the project

Python 3.12+, managed with [uv](https://docs.astral.sh/uv/). Pitch dashboard in `web/`.

```bash
uv sync                                  # install deps incl. dev tools
cp .env.example .env                     # fill in TEAM_API_KEY and GEMINI_API_KEY
brew install p7zip                       # 7z for the encrypted case zips
# unzip the shared "[PUBLIC] EHL Cases" folder into cases/ (gitignored)
git config core.hooksPath .githooks      # once: secret scan + ruff on commit, no push to main
uv run pytest -q
uv run ruff check . && uv run ruff format .
```

Hard constraint: proposal for `a` and `b` within 20 seconds of case release, submit before 60.

Pipeline (`c2f/`): `case.py` decrypt and load, `extract.py` LLM call 1 (line items), `assess.py` LLM call 2 (coverage and price quantiles, combined with `data/prices.csv`), `pricing.py` turns the belief into `a` and `b`, `api.py` key and submit (`docs/API_HANDBOOK.md`), `run.py` CLI. Every LLM call is metered; each run appends to `out/runs.jsonl`, summarized by `uv run python -m c2f.insights`. After each game `review.py` reconstructs fair/fraud verdicts and `t` bounds from the leaderboard into `out/games.jsonl` (automatic in `play`, manual via `uv run python -m c2f.review [game_id]`); `calibrate.py` turns them into a median shift and sigma floor for the next run. Model via `C2F_MODEL` (default `gemini-3.7-flash`, thinking level high, key `GEMINI_API_KEY`).

```bash
uv run python -m c2f.run sample samples/car_glass   # synthetic case, no API
uv run python -m c2f.run case 0 --dry        # test game: key, decrypt, extract, assess, price, no submit
uv run python -m c2f.run case 0              # same, then auto-submit
uv run python -m c2f.run play                # live loop over all scheduled games, auto-submit
uv run python -m c2f.run override 7 3 120 150   # human override for game 7, POS 3, resubmits
uv run python -m c2f.simulate                            # strategy benchmarks
```

Experimental prediction modes stay opt-in until they beat the current policy on reviewed
games. `monte-carlo` samples coverage, fair value and opponent behavior with deterministic
Sobol draws; it matches the analytic policy when coverage is certain and only pulls ahead when
coverage is doubtful (`docs/predictions.md`). `hmm` forecasts the next conservative/aggressive
opponent regime, and falls back to the pooled fit until six games contain enough observations
and both regimes are actually supported.

```bash
C2F_PRICING=monte-carlo C2F_OPPONENT_MODEL=hmm uv run python -m c2f.run sample samples/car_glass
uv run python -m c2f.fit "$C2F_TEAM" --hmm
```

Strategies and benchmarks in `strategies.py`, tournament simulator in `simulate.py`. `llm.py` races `gemini-3.7-flash` against `gemini-3.6-flash` and takes the first answer (3.7 returns 503 under load). `fit.py` refits the opponent model from leaderboard transactions before each game when `C2F_TEAM` (our leaderboard team name) is set; `uv run python -m c2f.fit <team>` prints the current fit. Decrypt, PDF parsing, LLM estimate and submit follow once we have the API handbook.

## Coding agents

- Rules for all agents live in `AGENTS.md`. Claude Code reads it via `CLAUDE.md`, Codex reads it directly. Both work after `uv sync` and the hooks command above.
- Git hooks in `.githooks/` (secret scan, ruff, no push to main) apply to humans and every agent.
- Agent hooks in `scripts/hooks/`: Claude Code (`.claude/settings.json`) runs auto-format on edit, force-push block and a lint check on stop; Codex (`.codex/hooks.json`) runs the force-push block and the lint check. Restart the agent session after changing hook config.

## Workflow

- `main` is protected: no direct pushes, every change goes through a pull request.
- Get one teammate to review before merging. Not enforced by GitHub, but the rule.
- Branch naming: `<firstname>/<topic>`, e.g. `steffen/auth-flow`.
- Squash merge only; the PR title becomes the commit message, so keep it descriptive.
- Head branches are deleted automatically after merge.
- Keep PRs small so reviews take minutes, not hours.
- Paste error output straight into your coding agent instead of building guard rails up front.

## Tooling

- Claude Code / Codex: repo rules live in `AGENTS.md` (`CLAUDE.md` points to it).
- Discord is the central communication channel of the event.

## Pitch dashboard

`web/` is the demo frontend for the pitch. It serves no other purpose and nothing in the case
pipeline depends on it.

```bash
uv run uvicorn c2f.web:app --port 8000
```

Three views: **Result** (live KPIs and the income/costs balance), **Case file** (a played case
as an annotated invoice, with the clause behind every coverage call and the sixty second
clock), **Decision engine** (the pipeline as a graph: upload a policy, a loss report, an
invoice and a photo, and every component lights up with its own interim result as it runs).

Notes:

- The leaderboard API sends no CORS headers, so the browser cannot call it directly. `c2f/web.py`
  proxies it, caches for five seconds and keeps the last good response in `out/web_cache.json`.
  If the network dies mid-pitch the page serves cached numbers with a staleness stamp.
- Case documents are never committed. `web/fixtures/*.json` holds only our own outputs and
  points at a folder under `cases/`; the policy text and invoice renders are read from disk at
  request time and simply do not appear if that folder is absent.
- "Run this case now" runs the real pipeline (parse, assess, calibrate, price, no submission).
  It needs a model key in `.env` and disables itself with an explanation when there is none.
- Model keys: `GEMINI_API_KEY` takes the Gemini path. Without it every call goes straight to
  `gpt-5.6-luna`, reading the OpenAI key from `OPENAI_KEY`, `OPEN_AI_API_KEY` or
  `OPENAI_API_KEY`, whichever the machine already has.
- "Load a case folder" on the Decision engine takes any case folder off disk and fills all four
  inputs from it: `policy*.txt`, `description*.txt`, the PDF and the first photo, skipping the
  `_pages` renders. Individual files can still be chosen or dropped one at a time.
- The Decision engine posts the four uploaded documents to `POST /api/pipeline/run`, which stages
  them under `out/uploads/` and streams one JSON event per pipeline step back as it happens, so
  the three assessment calls visibly run at once. Same key requirement, same explanation without
  one.
