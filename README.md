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
- [docs/architecture.md](docs/architecture.md): structural reference, system map, a diagram per step, module inventory, state layout, sharp edges
- [docs/experiments.md](docs/experiments.md): every documented experiment with its harness, evidence tier and result
- [docs/decisions.md](docs/decisions.md): decision log with reasons
- [docs/math.md](docs/math.md): derivation of the `a`/`b` rules, tables, simulation, calibration plan
- [docs/research.md](docs/research.md): leaderboard API, price sources, domain rules, extraction and LLM calibration references
- [docs/evaluation.md](docs/evaluation.md): game-by-game evaluation timeline and what we changed
- [docs/core-model-strategy-run-report.md](docs/core-model-strategy-run-report.md): game-by-game post mortem of games 1 to 28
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

Python 3.12+, managed with [uv](https://docs.astral.sh/uv/). Frontend comes later.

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

Pipeline (`c2f/`): `case.py` decrypt and load, `extract.py` line items (deterministic table parser, LLM only as fallback), `assess.py` four blind LLM voices for coverage and price quantiles, combined with `data/prices.csv`, `pricing.py` turns the belief into `a` and `b`, `api.py` key and submit (`docs/API_HANDBOOK.md`), `run.py` CLI. Every LLM call is metered; each run appends to `out/runs.jsonl`, summarized by `uv run python -m c2f.insights`. After each game `review.py` reconstructs fair/fraud verdicts and `t` bounds from the leaderboard into `out/games.jsonl` (automatic in `play`, manual via `uv run python -m c2f.review [game_id]`); `calibrate.py` turns them into a median shift and sigma floor for the next run. The `data/*.jsonl` files are committed snapshots, while `out/*.jsonl` is the live authority. Model via `C2F_MODEL` (default `gemini-3.7-flash`, thinking level low, key `GEMINI_API_KEY`); the Luna voice and the fallback use `OPENAI_KEY`.

```bash
uv run python -m c2f.run sample samples/car_glass   # synthetic case, no API
uv run python -m c2f.run case 0 --dry        # test game: key, decrypt, extract, assess, price, no submit
uv run python -m c2f.run case 0              # same, then auto-submit
uv run python -m c2f.run play                # live loop over all scheduled games, auto-submit
uv run python -m c2f.run override 7 3 120 150   # human override for game 7, POS 3, resubmits
uv run python -m c2f.backtest                # settle the shipped policy against every game played
uv run python -m c2f.scoreboard              # where the money went, and what our limit cost
uv run python -m c2f.review [game_id]        # rebuild verdicts and t bounds for a finished game
uv run python -m c2f.insights                # tokens and latency per model, from the run log
```

Two mandatory post-processors run after every production pricing decision. `adaptive-review`
may raise only `b` when recent rejection losses dominate. Its materiality scale comes from the
game's median incoming charge, and its response scales with each item's baseline and coverage
confidence instead of fixed EUR 200 to 500 bands or EUR 500 increments. `adaptive-filter` is
always last. It restores the baseline charges and positions, blocks exposure at coverage at or
below `2/3`, bounds stated values exactly, and admits an uplift only when at least two prior
games in the same trade show it is non-worse in both absolute-EUR and price-relative replay.

The production EUR 3,000 unstated limit remains the safe starting point. Repeated fair evidence
may support a higher item-specific ceiling for expensive categories; fraud-heavy or sparse
categories retain the starting limit. Every activation and no-op is written to `out/runs.jsonl`
under `plugins`, and an exception falls back to the guarded production baseline.

The two charge multiples in `pricing.py` were selected with `backtest.py`, which settles a candidate `a`/`b` against the charges the field actually sent and received in the reviewed games. `tests/test_backtest.py` alerts when another candidate gains at least EUR 5,000, avoiding churn on a shallow moving optimum. The coverage gate is deliberately *not* the argmax (decision 47), and the limit rule was measured and left alone (decision 45). `accept.py` fits the share of the field that pays a charge above `t`, and both `backtest.py` and `scoreboard.py` settle through it so a sweep and a digest can never disagree. `llm.py` calls `gemini-3.7-flash` with four retries on 429/503 and falls back to `gpt-5.6-luna`. Setting `C2F_TEAM` (our leaderboard team name) is what enables post-game review and calibration.

The synthetic tournament simulator, the fitted opponent model, the Monte Carlo and HMM prediction modes, the assessment bench and the walk-forward policy lab were removed once real reviewed games superseded them (decision 56).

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
