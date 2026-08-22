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
- [docs/research.md](docs/research.md): strategy notes (coverage, `t` estimation, `a`/`b` rules, opponent modelling)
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

TBD once the stack is set up. Hard constraint: proposal for `a` and `b` on screen within 20 seconds of case release, submit before 60.

Secrets in `.env`: `TEAM_API_KEY` (from QuantCo, one per team), LLM key. Never commit them.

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
