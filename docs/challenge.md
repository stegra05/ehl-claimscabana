# QuantCo Claim to Fame

Source: `docs/quantco-claim-to-fame-slides.pdf`. A separate handout with full rules exists; update this file once we have it.

## The game

P&C (property and casualty) claims. Every round, every team plays two roles at once against every other team:

- **Issuer**: set a charge price `a` per invoice line item. This is what we bill opposing teams.
- **Insurance**: set an acceptance limit `b` per line item. This is the maximum we pay when we receive the same line item from another team.

Each line item has a **hidden fair value `t`** (expert accepted price).

- `a <= t` is fair, `a > t` is fraud.
- Issuer goal: maximize revenue, i.e. price as high as possible without crossing `t`.
- Insurance goal: minimize payout, i.e. set `b` as low as possible without rejecting fair claims.
- If we decline (opponent's `a > b`) and our `b` is below the expert accepted price: we pay the payout **plus a penalty**.

Leaderboard: income, costs, net. Methodology and style are also judged.

## Round format

- New case every 10 minutes.
- 1 minute to analyze and submit `a` and `b`.
- Input per round: damage description (text), `policy.txt`, invoice with line items (qty, unit, unit price, VAT, total), optional photo.

## Open questions for the handout

- Exact payoff when `a > t` (rejected only, or penalty for issuer too)?
- Is the counterparty's decision `a <= b` or does the expert price `t` enter on the insurance side as well?
- Is `a`/`b` per line item or per invoice total? Net or gross (VAT)?
- How is `t` determined (expert table, market prices, policy caps)?
- Do we see past rounds' `t` and opponents' `a`/`b` afterwards?
- Does the policy define coverage exclusions or caps that change `t`?
