# QuantCo Claim to Fame

Full rules: `docs/GAME_DESCRIPTION.md`. Slides: `docs/quantco-claim-to-fame-slides.pdf`. Leaderboard: https://c2f.public.quantco.cloud/leaderboard/

## One round in one paragraph

A case is released as an encrypted zip. We fetch the decryption key from the API, decrypt with 7-Zip, and have **exactly one minute** to submit. The case contains `policy.txt`, `description.txt`, `invoices.pdf` (line items **without prices**, we set them) and optionally images. For every line item we submit a charge price `a` and an acceptance limit `b`, both as **gross total per line item** (quantity times unit price, incl. VAT). Default for both is 0. Later submissions overwrite earlier ones.

## Payoffs

Secret threshold `t` per line item = max price a claims expert would accept. **`t = 0` for items not covered by the policy.** We are matched against every other team in both roles.

|                           | `a <= t` fair                          | `a > t` fraud                                 |
| ------------------------- | -------------------------------------- | --------------------------------------------- |
| `a <= b` accepted         | insurer pays `a`, issuer gets `a`      | insurer pays `min(a, c)`, issuer gets `min(a, c)` |
| `a > b` rejected          | insurer pays `1.5a`, issuer gets `a`   | nobody pays                                   |

`c` is a secret cap with `c >= 4t`, so it rarely matters.

What follows from the table:

- **A fair charge is always paid.** If `a <= t`, we get `a` no matter what the opponent does. Our only issuer risk is crossing `t`.
- **Fraud pays only if the opponent is sloppy.** If `a > t`, we get paid only when `a <= b_opp`.
- **Wrongful rejection costs 0.5a extra**, not the whole claim. Accepting a fraudulent item costs the whole `a`. So rejecting is cheaper than accepting once the chance that the item is fraudulent exceeds 1/3.
- **Coverage is the biggest lever.** An uncovered item has `t = 0`: any `a > 0` is fraud, any `b > 0` can pay out for nothing. A covered item with `b = 0` costs us `1.5a` against every opponent.
- Income and costs are separate sums; net = income minus costs. The two roles can be optimized independently given the same estimate of `t`.

## Operations

- Registration in person, one API key per team, never share it, never commit it.
- Shared folder with encrypted case zips, `starter_script.py`, `pixi.toml`, `API_HANDBOOK.md`. Case 0 is a test case.
- Starter needs `TEAM_API_KEY`, `OPENAI_KEY`, Python packages `requests`, `openai`, and `7z` on PATH (`brew install p7zip`).
- One person runs and submits. Games may run throughout the tournament, so the runner must be scheduled.
- Endpoint accepts any well-formed JSON. Details in `API_HANDBOOK.md` once we have it.

## Judging

Net money plus a short strategy write-up shortly before the end. Top teams present. Methodology counts.

## Fair play

No cross-team coordination, no key sharing, no probing the platform. Everything inside the team is allowed, including LLMs and manual work.

## Schedule and data after rounds

100 games, Sat 15:00 to Sun 11:50 local, one every 12.6 minutes (leaderboard API, see
`docs/research.md`). After each game the leaderboard exposes every team's charge per item
and whether it was accepted, plus per-team counters for wrongful accepts, rejections and
penalties. `t` is never exposed.

## Open questions

- API handbook: submission JSON schema, timing of key release, whether `team` in the
  transactions endpoint must be our own name.
- Absolute floor of the cap `c`.
- Policy format: deductible, per-item caps, exclusions.
