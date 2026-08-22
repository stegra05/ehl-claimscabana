# Claim to Fame — Evaluation Pipeline: Build Context

## 1. Challenge overview

"Claim to Fame" (hosted by QuantCo) is a multi-team leaderboard competition. Every round, all teams
receive the same insurance claim and price it from **both sides simultaneously**:

- **Issuer (handyman) role**: set a charge price `a` per line item on the invoice — what you'd bill for it.
- **Insurer role**: set an acceptance limit `b` per line item — the max you'd pay if that same line item
  (from any other team) landed on your desk.

Every team is matched against every other team, in both roles, each round — so with `N` teams there are
`N-1` issuer-transactions and `N-1` insurer-transactions per line item per round for you specifically.

**Round mechanics:**
- A new case drops at regular intervals (stated as both "every 15 minutes" and "every 10 minutes" in
  different source materials — confirm the actual cadence via `GET /api/games/list`'s `start_time`s once
  a few real games are visible).
- Once released, you fetch a decryption key from the API, decrypt the case `.zip`, and have **exactly
  1 minute** to analyze and submit `a`/`b` for every line item.
- Case contents: `policy.txt` (coverage terms), `description.txt` (damage description), `invoices.pdf`
  (unpriced line items), optionally `images.png`.
- Team name: **Codacabana**.

## 2. Payoff mechanics (as documented in the game rules)

Each line item has a **secret fair-value threshold `t`** (t = 0 if the item isn't covered by the policy)
and a **secret payment cap `c`**, shared across all teams, where `c ≥ 4t`.

| | `a ≤ b` (accepted) | `a > b` (rejected) |
|---|---|---|
| **`a ≤ t`** (fair) | Insurer pays `a`, issuer gets `a` | Insurer pays `1.5a` (wrongful-reject penalty), issuer still gets `a` |
| **`a > t`** (fraud) | Insurer pays `min(a, c)`, issuer gets `min(a, c)` | No money flows |

**⚠️ CONFIRMED: `t`, the fraud penalty, and real settlement amounts are NEVER exposed to teams** — not via
the documented API, not via the leaderboard's transactions view. See §3. These rules are real and still
govern scoring, we just can't observe them directly; treat everything below as designed around that blind
spot, not around learning `t` itself.

**Still-relevant derived insight:** in the fair zone, the issuer gets paid `a` regardless of accept/reject.
The issuer's payoff is essentially independent of any opponent's `b` as long as `a ≤ t`. Pushing `a` above
a good-faith fair-value estimate only pays off via the capped fraud-zone payout, and should generally lose
against a well-estimated price — this logic still holds even though we can't verify `t` directly, since
the underlying game rules haven't changed, only our visibility into them.

## 3. What's actually observable (revised — this replaces the original "learn t from rejections" design)

**The leaderboard exposes a transactions endpoint:**
`GET https://c2f.public.quantco.cloud/leaderboard/api/transactions?game_id={id}&team=Codacabana&page={n}`

Response shape:
```json
{
  "items": [
    {"issuer": "Alpha", "reviewer": "Codacabana", "line_item_index": 1, "accepted": true, "amount": 0.0}
  ],
  "page": 1, "page_size": 100, "total": 576, "total_pages": 6
}
```
Paginated (page_size 100), filtered server-side by `game_id` and `team` (necessary — the unfiltered log is
~12.25M rows at tournament scale, per the page's own source comments). Only returns rows where the given
`team` is either issuer or reviewer.

**Superseded finding — see the box below.** An earlier version of this doc claimed `amount` was just the
issuer's own submitted charge price, echoed identically regardless of accept/reject, and NOT a computed
settlement. That reading is wrong. **No field for `t` or fair/fraud status exists in this endpoint** —
that part still holds — but `amount` *is* a real per-row settlement, not an echo.

> **Resolved (was a standing disagreement, now confirmed):** `amount` is the real settlement for that one
> issuer/reviewer pairing, exactly as the payoff table in §2 predicts:
> - **As issuer:** `amount` = what we're paid — nonzero whenever our charge was accepted, *or* whenever
>   it was fair (`a <= t`) even if this particular reviewer rejected it (fair still pays on reject, just
>   costs the insurer the 1.5x penalty instead of us). Zero only when rejected *and* fraud (`a > t`).
> - **As reviewer:** `amount` = what we pay — nonzero whenever we accepted, *or* whenever we rejected but
>   the issuer's charge was actually fair (wrongful reject, we still owe). Zero only when we correctly
>   rejected a fraud charge.
>
> This is exactly what `c2f/review.py` already implements and has validated against an exact income
> reconciliation on real games (`docs/evaluation.md`) — this doc's original §3 reading was a
> mis-generalization from a single example item that happened to be fair (constant `amount` either way,
> not actually distinguishing the two theories). See §9 for what this means for
> `c2f/bucket_estimator.py`, whose market signal was built on the old, wrong reading and still
> has a real bias as a result.

This kills the original design (rejections as free, exact bounds on `t` — there's no ground truth to
shrink toward, ever) and replaces it with two different, well-posed problems:

**1. Market-consensus estimation.** Whenever Codacabana is the reviewer, every other issuing team's
submitted `a` for that line item is visible. If competitors are also playing something like "price near
fair value, don't gamble into the fraud zone" (the dominant strategy under the payoff table above), the
field's median/consensus charge is a noisy, *unverified* proxy for `t`. Blend this into the bucket estimate
with the same shrinkage math as before — just honestly relabeled as "market consensus," not "observed t."
Zero-amount rows are almost always non-submitting teams (game default), not real prices — exclude them.

**2. Acceptance record (not yet a full model).** Whenever Codacabana is the issuer, `accepted` tells you
whether that specific reviewer's `b` was ≥ your `a`, with no `t` needed at all. Logged raw as (price,
accepted) pairs per bucket; fitting an actual acceptance-probability curve (e.g. isotonic regression) is a
follow-up step, not yet implemented.

**Guardrail — the trap worth naming explicitly:** problem 2 optimizes acceptance rate, not fairness, and
the fraud penalty never shows up in this data either. An estimator that only chases "accepted more = good"
has no signal telling it when it's drifted into the fraud zone. The acceptance record should only ever be
used to fine-tune *how close to* the market-consensus estimate to price — never to justify pricing above
it. The heuristic + market-consensus blend (problem 1) is the only guardrail against overcharging that
exists in this design; losing sight of that is the realistic failure mode.

## 4. System architecture — two pipelines split by the 1-minute clock

**Submission pipeline** (separate component): must do nothing but read already-computed state and act — no
training, no API polling for results, no heavy computation. Reads a persisted per-bucket estimate table,
extracts features from the new case, looks up/predicts `a` and `b`, submits, and logs
`{case_id, bucket, role, value_submitted}` for later use. This is the only way to reliably stay inside the
1-minute window.

> **Deliberately not wired up yet:** as of this doc's last update, `c2f/run.py`'s actual pricing decision
> (`assess` → `calibrate` → `fit.opponents` → `pricing.decide`) never reads `BucketStore`, `ItemStore`, or
> anything from `c2f/eval_ingest.py` — verified by grep, zero references outside the evaluation-pipeline
> files themselves. The one touchpoint (`eval_ingest.record_submission`, called from `run_case`) is
> write-only and runs after `subs` is already decided and submitted. This paragraph describes the
> eventual intent; don't treat it as already implemented, and don't wire `BucketStore`'s `a`/`b` into
> pricing without checking first — it's an explicit choice to keep the eval pipeline observational
> (write data, print a summary) rather than feeding back into submission decisions, for now.

**Evaluation pipeline** (what's being built): runs off-clock, in the gap between one round's results
landing and the next case dropping. Owns all learning and state updates.

```
[evaluation pipeline]
after a game's transactions become available:
→ pull GET /leaderboard/api/transactions?game_id={id}&team=Codacabana (paginate as needed)
→ tag each line item with its bucket_id (via this repo's feature-extraction/case-to-bucket mapping)
→ log the raw rows: TransactionLog.append_batch(game_id, line_item_index, bucket_id, items)
→ compute this game's market signal per bucket: the median of (field amount / our own
   heuristic median for that same item), a scale-free ratio -- see §10
→ fold into the estimate: BucketStore.apply_market_ratio(bucket_id, ratio)
→ (later) fit an acceptance curve from TransactionLog.acceptance_pairs(bucket_id) and use it to
   tune how close to the estimate to price — never to push above it
→ atomically write updated state back (handled by BucketStore.save() — temp file + rename, so the
   submission pipeline never reads a half-written sheet)
```

## 5. Implementation status

`c2f/bucket_estimator.py` (in this repo) implements and tests, against real pulled data:
- `update_log_ratio()` / `update_log_spread()` — shrinkage on the scale-free log-ratio (§10), not
  on a price; `price_item()` applies the result to one item's own heuristic median
- `BucketStore` — the CSV "sheet" of per-bucket state (`kappa`, `sum_log_ratio`,
  `sum_sq_log_ratio`, `n_obs`, `log_ratio`, `log_spread`), atomic-written. No absolute prices:
  a bucket spans items orders of magnitude apart, so only the correction factor lives here
- `TransactionLog` — append-only CSV log of raw transaction rows, each carrying the heuristic
  median we had for that item, with `market_ratios(bucket_id)` and `acceptance_pairs(bucket_id)`
  query helpers
- `ItemStore` — one row per `(game_id, line_item_index)`, atomic-written, upsert semantics. Holds what
  BucketStore/TransactionLog can't: `our_b` (never appears in `/transactions` data — only exists here,
  sourced from the submission pipeline's own log) and a flexible JSON `features` column, which makes this
  the natural feature store for the later regression model. Joinable against `TransactionLog` by
  `(game_id, line_item_index)` and against `BucketStore` by `bucket_id` (`for_bucket()` helper).

`c2f/eval_client.py` and `c2f/eval_ingest.py` (added after this doc was written — see their module
docstrings) implement the pieces this doc originally listed as not-yet-built: the paginated client
(pluggable auth, dry-run/fixture replay), the bucket-mapping lookup via `ItemStore.get`, the per-game
ingestion loop, idempotency tracking, and completed-game gating. `c2f/run.py`'s submission path now writes
`ItemStore` rows (`bucket_id` = the LLM-assessed `trade`, e.g. `maler`/`sanitaer`/`elektro`) so the
evaluation pipeline has something real to resolve against.

**Still not implemented / explicitly out of scope:**
- Fitting an actual acceptance-probability curve from `acceptance_pairs()` (isotonic regression or similar)
- Regression-based generalization across buckets
- Excluding capped fraud settlements from the market ratio (needs other teams' transactions, §7 item 5)

## 6. Confirmed API details

**Submissions:**
- `PUT /api/games/{game_id}/submissions`, body = JSON array of `{index, charge_price, acceptance_limit}`.
  `index` is scoped to line items **within that one game/case** — not a global bucket ID.
- **Upsert / last-write-wins** — partial or early submissions can be overwritten as the 1-minute window
  continues.
- Omitted line items default to `charge_price=0, acceptance_limit=0` and **still participate in
  transactions** — matches the desired excluded-item behavior; just omit the index for invalid items.
- Both values must be finite and nonnegative (`422` otherwise) — clamp before submitting.
- Requires `X-API-Key` header (issued per team by an admin).

**Transactions (leaderboard, not in `API_HANDBOOK.md`):**
- `GET https://c2f.public.quantco.cloud/leaderboard/api/transactions?game_id={id}&team={team}&page={n}`
- Paginated, `page_size=100`; response includes `total` and `total_pages`.
- Fields per item: `issuer`, `reviewer`, `line_item_index`, `accepted`, `amount` (= the real
  per-reviewer settlement, see §3).
- **Resolved:** no auth needed. `c2f/api.py`'s leaderboard calls (`transactions`, `games`, `performance`,
  `standings`) already hit this same endpoint with no `X-API-Key` header and have worked across two real
  games. `c2f/eval_client.py` defaults to no auth for the same reason, but keeps it pluggable
  (`EVAL_AUTH_MODE`, reusing `TEAM_API_KEY` if set) in case that changes.

- **Submission log** (internal, written by the submission pipeline, read by the evaluator):
  `{case_id, timestamp, line_item_index, bucket_id, role: issuer|insurer, value_submitted}`

## 7. Open questions

1. **Does the top-level leaderboard/standings view expose any aggregate score or margin per team** (even
   without per-transaction detail)? If so, it may be the only place indirect feedback on the invisible
   fraud penalty leaks through, in aggregate — worth the same DevTools check on that view specifically.
2. ~~Does the `/transactions` endpoint need the `X-API-Key` header, or a separate session/cookie?~~
   **Resolved, see §6: no auth needed**, confirmed by `c2f/api.py`'s already-working leaderboard calls.
3. Actual round interval — `GET /api/games/list` returns every game's `start_time`; compute directly from
   real data rather than relying on conflicting "10 min" / "15 min" figures from other source materials.
4. Is market-consensus signal worth the added complexity given it's unverified (competitors could be
   pricing badly or adversarially)? Worth a gut-check once a few real games' worth of data is in — if the
   field's spread is huge, the heuristic alone may be more trustworthy than blending in noisy consensus.
5. ~~The `amount`-semantics disagreement between this doc's §3 and `c2f/review.py`~~ **Resolved, see §3** —
   `c2f/review.py`'s reading is confirmed correct. What's still open: `c2f/bucket_estimator.py`'s
   the market ratio doesn't yet act on that resolution — a single accepted row is still
   ambiguous between "genuinely fair" and "fraud we mistakenly accepted," which needs another team's own
   transactions to resolve, same as `c2f/review.py` does. **This is the one remaining blocker on
   trusting the estimator's output.**
6. ~~`TransactionLog.market_prices()` re-reads all historical rows on every call, double-weighting
   history against what the kappa shrinkage math intends.~~ **Fixed**: `ingest_game()` now folds only
   the current game's rows, which it already holds in memory. `TransactionLog.market_ratios()` still
   exposes the full history, but for later analysis and regression, not for the per-round update.

## 8. Explicitly out of scope for this component

- The submission pipeline itself (separate component; must stay a fast, pure lookup) — except for the
  minimal `ItemStore` write it now does right after a real submit, added so the evaluation pipeline has a
  `bucket_id` to resolve transactions against (see `c2f/eval_ingest.record_submission`).
- The feature-extraction pipeline (PDF/text parsing, policy-coverage and relatedness classification) —
  assumed to already exist or be built separately; the evaluation pipeline consumes its bucket/feature
  output as given. (`bucket_id` is currently just the LLM-assessed `trade` field, a coarse stand-in — see
  `c2f/eval_ingest.py`.)
- The deterministic "not covered / unrelated → a=0, b=0" fraud gate — handled upstream of pricing, not
  part of the learning loop.

## 9. Handover — what changed in the submission pipeline, for whoever runs `play`

One change is live in `play()`, one exists but is deliberately not called yet — worth knowing before you
pull, not after:

1. **`run_case()` now writes an `ItemStore` row per submitted item, right after a real (non-dry) submit.**
   `bucket_id`, `our_a`, `our_b`, plus a small `features` dict (`description`, `quantity`, `unit`, `kind`,
   `median`, `sigma`, `p_covered`) — see `c2f.eval_ingest.record_submission`. `bucket_id` is currently just
   the LLM's `trade` field (it was already being returned by the assess call, just previously discarded
   into the reasoning-text prefix — no new LLM call, no added latency). This exists because nothing was
   writing `ItemStore` before: without it, `c2f.eval_ingest.ingest_game` has no `bucket_id` to resolve a
   game's transactions against and has to skip every item. Wrapped in its own try/except in `run.py` —
   runs strictly after `api.submit()` already returned, so a failure here can't affect a real submission;
   only a console line gets printed. Live in `play()` today.
2. **`play()` also prints a per-item console summary after every completed game**
   (`eval_ingest.summarize_pricing`, called from inside `review_finished()`) of whether our `a`/`b` were
   too high/low — reusing `review.log_review()`'s already-computed `verdict`/`penalty_cost`/
   `wrong_accept_cost` per item, not re-deriving fair/fraud itself. No extra API calls, no extra latency.
   Live in `play()` today.
3. **`eval_ingest.ingest_finished()` exists (folds completed games' transactions into `BucketStore`) but
   is *not* called from `play()`.** The call was added and then deliberately removed after a review
   surfaced two real problems, both now partly addressed but not enough to auto-enable it:
   - **Unbounded off-clock work, no cap.** `play()`'s `wait` (seconds until the next game) is computed
     once; `review_finished()`/`ingest_finished()` then do real paginated network I/O (`eval_client`'s
     per-page timeout is 10s) before `wait` is used to sleep. A large backlog of unreviewed games could
     still eat into the next game's submission window even after accounting for elapsed time (which is
     now fixed — see the `wait` recompute in `play()`). There's no cap on the off-clock work itself.
   - **`BucketStore.apply_market_observation()` raised for any never-seeded bucket** (`KeyError`, since
     renamed to `apply_market_ratio()` and made seed-on-demand) — and
     nothing seeds `BucketStore` in production, so this would fire on literally the first bucket any real
     game touched. Worse, `TransactionLog.append_batch()` had already written that game's rows by the
     time the raise happened, but the game never got marked ingested (the raise skipped past
     `mark_ingested()`) — so a retry would re-fetch and duplicate those rows. **Fixed**: `ingest_game()`
     now seeds a bucket lazily, from the item's own recorded LLM median, the first time it's touched.
   - **Now fixed too**: the magnitude pooling (§10) and the history double-weighting (§7 item 6).
   - Still open, and still the reason not to auto-enable: the `amount`-semantics correction (§7 item 5),
     plus the uncapped off-clock work above.
   - Run `uv run python -m c2f.eval_ingest [game_id]` manually until you're comfortable with these.

**Why this matters for the regression idea:** `ItemStore` is a natural feature store (see §5) — one row
per `(game_id, line_item_index)`, holding what we actually submitted plus a feature snapshot, joinable
against `c2f/review.py`'s per-item verdicts by the same key. That join is now possible for the first time;
before this change `ItemStore` didn't exist anywhere and nothing was being logged into it. If you want
richer features than what's captured today (e.g. the actual `data/prices.csv` row matched, not just
`trade`), `record_submission()` in `c2f/eval_ingest.py` is the one place to extend — `features` is
free-form JSON, so nothing downstream needs to change shape to accept more fields.

**Worth resolving before leaning on this for a regression target:** the standing `amount`-semantics
disagreement in §3/§7 between this doc's original reading and `c2f/review.py`'s (already-validated)
reading. If you're going to use `review.py`'s verdicts as regression labels, that reading is the one to
trust — it's the one checked against an exact income reconciliation on real games.

## 10. Why a bucket stores a ratio, not a price

`bucket_id` is currently the LLM-assessed trade (`maler`, `sanitaer`, ...), which pools line items
spanning orders of magnitude: a 40 EUR touch-up and a 3000 EUR repaint are both `maler`. The original
design folded raw amounts into a per-bucket price, so `median(market_prices("maler"))` mixed those two
into a number that described neither item, and the update then dragged both toward it. The coarse
`unknown` bucket (items with no assessed trade) made this maximally bad.

A bucket now stores no absolute price at all. Each observation is measured against our own per-item
heuristic, the LLM's gross-total median, which is the same basis as the settled `amount`:

```
y = log(field amount / our median for that same item)
```

That is scale-free. The touch-up and the repaint both contribute `y ≈ 0` when the field agrees with us
and `y ≈ +0.18` when the field prices 20% above us, whatever their size. The bucket keeps the shrunk mean
of `y` (`log_ratio`, prior 0 with weight `kappa`) and its shrunk spread (`log_spread`), and
`BucketRow.price(item_median)` applies both back multiplicatively at the point of use. Pooling across
magnitudes becomes the point rather than the bug, and `unknown` degrades to merely imprecise (an average
field bias, still applied proportionally per item) instead of actively wrong.

Practical consequences:
- An item recorded without a usable `features["median"]` carries no ratio and is skipped. There is no
  fallback to an absolute amount, because there is nothing meaningful to fall back to.
- `TransactionLog` rows carry `our_median` so a logged row stays interpretable on its own.
- Bucket seeding needs no heuristic, so `apply_market_ratio()` just creates the row on first touch. The
  old `KeyError`-on-unseeded-bucket footgun (§9) is gone by construction rather than by lazy seeding.
