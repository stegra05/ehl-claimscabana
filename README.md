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

Python 3.12+, managed with [uv](https://docs.astral.sh/uv/). Frontend comes later.

```bash
uv sync                                  # install deps incl. dev tools
cp .env.example .env                     # fill in team, Gemini and OpenAI keys
brew install p7zip                       # 7z for the encrypted case zips
# unzip the shared "[PUBLIC] EHL Cases" folder into cases/ (gitignored)
git config core.hooksPath .githooks      # once: secret scan + ruff on commit, no push to main
uv run pytest -q
uv run ruff check . && uv run ruff format .
```

Hard constraint: proposal for `a` and `b` within 20 seconds of case release, submit before 60.

Pipeline (`c2f/`): `case.py` decrypts and loads; `invoice.py` parses line items
deterministically, with `extract.py` using an LLM only if parsing fails; `assess.py` estimates
coverage and price quantiles; `calibrate.py` corrects those estimates; `pricing.py` produces
`a` and `b`; `api.py` submits them; and `run.py` owns the CLI. Every LLM call is metered. Each
run appends its inputs, configuration hashes, Git SHA, estimates and submissions to
`out/runs.jsonl`, summarized by `uv run python -m c2f.insights`.

After each game, `review.py` reconstructs fair/fraud evidence and `t` bounds from every page
of leaderboard transactions into `out/games.jsonl`. The committed `data/games.jsonl` seeds a
fresh checkout; live records are merged by game id and override the committed version, so a
long-running session learns new results without losing its historical prefix. The assessment
uses three Gemini voices and one GPT Luna voice. Configure them with `GEMINI_API_KEY`,
`OPENAI_KEY`, `C2F_MODEL` and `C2F_FALLBACK_MODEL`.

```bash
uv run python -m c2f.run sample samples/car_glass   # synthetic case, no API
uv run python -m c2f.run case 0 --dry        # test game: key, decrypt, extract, assess, price, no submit
uv run python -m c2f.run case 0              # same, then auto-submit
uv run python -m c2f.run play                # live loop over all scheduled games, auto-submit
uv run python -m c2f.run override 7 3 120 150   # human override for game 7, POS 3, resubmits
uv run python -m c2f.simulate                            # strategy benchmarks
uv run python -m c2f.backtest                            # settle the shipped policy against every game played
```

Experimental prediction modes are offline research and do not change the live submission.
Monte Carlo candidates are evaluated by `c2f.policy_lab`. The HMM forecast is available only
through the research command `c2f.fit --hmm`; it is not a production activation switch.

```bash
uv run python -m c2f.policy_lab
uv run python -m c2f.fit "$C2F_TEAM" --hmm
```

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
charges, and if the controller raises, the submission is left exactly as it stood before it ran,
with the exception type recorded under `plugins.errors`.

The two charge multiples in `pricing.py` were selected with `backtest.py`, which is a
leave-one-game-out diagnostic and not a strict temporal replay. Strict expanding-window
promotion lives in `policy_lab.py`. Strategies, Monte Carlo, HMM and the tournament simulator
remain research modules until they pass those promotion gates. `uv run python -m c2f.fit
<team>` prints the pooled opponent fit; `--hmm` prints the experimental HMM fit.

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
