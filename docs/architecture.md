# Architecture

What each module is, when it runs, and how the pieces connect. Maths in `docs/math.md`, rules
in `docs/challenge.md`, measured outcomes in `docs/experiments.md`. Read §1 for the shape and
§2 to find anything; the rest is one box each.

---

## 1. System map

The live path is the only thing on the 60 second clock; everything else is between-games work
or an offline harness.

```mermaid
flowchart TB
    subgraph live["A. Live case path, on the clock, hard deadline 60s"]
        direction LR
        RUN["run.py<br/>orchestrator"]
        CASE["case.py<br/>decrypt + load"]
        INV["invoice.py / extract.py<br/>line items"]
        ASS["assess.py + llm.py<br/>4 blind voices"]
        CAL["calibrate.py<br/>measure spread"]
        PRI["pricing.py<br/>a and b"]
        PLG["plugins.py<br/>opt-in post-processors"]
        API["api.py<br/>PUT submission"]
        RUN --> CASE --> INV --> ASS --> CAL --> PRI --> PLG --> API
    end

    subgraph between["B. Between games, off the clock"]
        direction LR
        REV["review.py<br/>reconstruct verdicts and t bounds"]
        SCO["scoreboard.py<br/>cost digest + limit sweep"]
    end

    subgraph offline["C. Offline harness, never in the window"]
        direction LR
        BAC["backtest.py + accept.py<br/>settle a pricing constant"]
    end

    subgraph store["D. State"]
        direction LR
        RUNS[("out/runs.jsonl<br/>every run, full detail")]
        GAMES[("out/games.jsonl<br/>settled games, item verdicts")]
        PRICES[("data/prices.csv<br/>market price table")]
        ITEMS[("state/eval/items.csv<br/>tracked per-item record")]
    end

    ZIP[("cases/case_NN.zip<br/>encrypted")] --> CASE
    API --> GAMEAPI[("Game API")]
    GAMEAPI --> RUN
    LB[("Leaderboard API")] --> REV
    PRICES --> ASS
    GAMES --> ASS
    GAMES --> CAL
    API --> RUNS
    API --> ITEMS
    REV --> GAMES
    GAMES --> BAC
    GAMES --> SCO
    HUM(["Human"]) -.->|"run.py override"| API
```

The two arrows from `out/games.jsonl` back into assessment and calibration are the learning
story that closes by itself (§11).

---

## 2. Module inventory

**clock** runs inside the 60 second window, **gap** between games with a deadline, **offline**
when a human starts it.

| Module | When | Role |
| --- | --- | --- |
| `run.py` | clock | CLI and orchestrator: `case`, `sample`, `play`, `override`. Owns the timeline and the run log. |
| `api.py` | clock | Game API: game list, decryption key, PUT submissions. Plus the four unauthenticated leaderboard reads. |
| `case.py` | clock | 7z decrypt, then read `policy.txt`, `description.txt`, the PDF text layer, render pages, collect photos. |
| `invoice.py` | clock | Deterministic ITEMS table parser over PyMuPDF word boxes. The primary extraction path. |
| `extract.py` | clock | Wraps `invoice.parse`; falls back to a structured LLM call when the layout is not recognised. |
| `assess.py` | clock | The assessment: prompt, four parallel voices, aggregation, keyword caps. Produces `Estimate` per item. |
| `recall.py` | clock | Retrieves the same expert's earlier verdicts for the line item being priced, and attaches them to its prompt. |
| `llm.py` | clock | One structured call. Gemini first with retries, OpenAI as fallback. Meters every call. |
| `calibrate.py` | clock | Fits the error spread from reviewed games, floors sigma and normalises trade labels. |
| `pricing.py` | clock | `Estimate` to `Submission`: the charge rule, the limit rule, the policy-ceiling guard. |
| `plugins.py` | clock | Opt-in post-processors around an unchanged production policy, gated by `C2F_PLUGINS`. |
| `reviewer_feedback.py` | clock | The one plugin: a bounded reviewer-limit controller. Only touches `b`. |
| `models.py` | clock | Pydantic contracts: `LineItem`, `Case`, `Estimate`, `Opponents`, `Submission`. |
| `paths.py` | clock | Resolves the game and run logs, per call and never at import. |
| `ui.py` | clock | Terminal formatting: rules, step timings, the pricing table, reasoning. |
| `eval_ingest.py` | clock | `ItemStore` plus passive post-submit logging; `summarize_pricing` prints the post-review digest. |
| `review.py` | gap | Reconstructs per-item verdicts and `t` bounds from the leaderboard into `out/games.jsonl`. |
| `scoreboard.py` | gap | Post-game digest: where the money went, and what the acceptance limit cost. Deadline-aware. |
| `eval_client.py` | gap | Paginated, defensive client for the undocumented transactions endpoint. Used by `scoreboard.py`. |
| `accept.py` | offline | Maximum-likelihood model of how much of a charge above `t` the field pays. |
| `backtest.py` | offline | Settles a candidate `a`/`b` against the charges the field actually sent and received. |
| `price_sweep.py` | offline | Sweeps candidate price-selection rules, reporting settled money next to the estimator slope. |
| `bench.py` | offline | A/B one assessment prompt against another on played games, scored on accuracy and on settled money. |
| `insights.py` | offline | Latency and token summary per model and call from the run log. |
| `web.py` | offline | Pitch dashboard: serves `web/`, proxies the leaderboard, streams a live pipeline run. Nothing on the clock depends on it. |

`scripts/decrypt_cases.py` decrypts released case zips in bulk. PR #34 deleted eleven research
modules real games had superseded; their results survive in `docs/experiments.md`.

---

## 3. Timeline of one round

One process for the whole tournament. Its job between games matters as much as its job during
one.

```mermaid
sequenceDiagram
    autonumber
    participant P as play loop
    participant G as Game API
    participant L as Leaderboard API
    participant F as filesystem

    Note over P: gap, more than 120s to the next start
    P->>L: review_finished: completed games not yet in out/games.jsonl
    L-->>P: transactions, performance, standings
    P->>F: append reviewed game to out/games.jsonl
    Note over P: only if more than 90s left
    P->>P: post_game_digest, hard budget = time_left - 60s
    P->>P: countdown to start_time

    Note over P: the clock starts
    loop until 200, max 45s
        P->>G: GET /api/games/{id}/key
        G-->>P: 403 before start, then decryption_key
    end
    P->>F: 7z x, load policy, description, PDF text, page renders, photos
    P->>P: extract line items, deterministic parser
    P->>G: PUT provisional submission, 250/0 per item
    P->>P: assess, 4 voices in parallel, 15s deadline
    P->>P: calibrate, price, apply plugins
    P->>G: PUT final submission
    G-->>P: acknowledgement, checked position by position
    P->>F: submission.json, receipt, out/runs.jsonl record
    Note over P: human may override single positions for the rest of the minute
```

Guard rails in that sequence: `KEY_TIMEOUT_SECONDS = 45` bounds the polling loop,
`CASE_WINDOW_SECONDS = 60` is subtracted from the digest budget so off-clock work cannot eat
the window, and `run_case` is wrapped per game so one failure does not end the session.

---

## 4. Intake and extraction

`case.load` rglobs the decrypted folder for `policy*.txt`, `description*.txt`, the PDF and any
photos, and renders the PDF pages at 110 dpi into `_pages/`. Downstream code tells renders from
photos by that marker; the production assessment sends no image at all.

Extraction is deterministic first because the printed POS numbers are the submission index and
getting them wrong misprices every item after the shift. `invoice.parse` finds the header row
(`POS DESCRIPTION AMOUNT UNIT`, or German `MENGE EINHEIT BESCHREIBUNG`), assigns PyMuPDF words
to columns by x, groups rows by rounded y, and reads position, description, quantity and unit.
German `1.250,00` becomes `1250.0`. If positions are not strictly increasing a Gemini
structured call takes over.

- Gaps in the numbering are fine, only non-increasing positions are rejected. Game 11 lost
  36,017 EUR to a strict `1..n` check that refused a legitimately gapped invoice three times.
- A dash in the quantity column parses as `0.0`, not an error, and flags `no quantity`. Every
  such item observed so far went unpaid, so the flag hard-caps coverage.

---

## 5. Assessment

The single most valuable and most expensive step. Four blind voices answer the same question
and are aggregated by the median in log space.

```mermaid
flowchart TD
    subgraph prompt["Prompt assembly"]
        POL["policy.txt"] --> TXT
        DESC["description.txt"] --> TXT
        ITEMS["LineItems as JSON lines"] --> TXT
        LES["recall: earlier verdicts on this line<br/>+ lessons_block: up to 40 verdicts"] --> TXT
        TXT["user text"]
        SYS["INSTRUCTIONS: senior claims expert.<br/>1. p_covered  2. p10 / median / p90<br/>+ stated_value, trade, kind"]
    end

    TXT --> G1["Gemini 3.7 Flash, low<br/>price table as low/high ranges"]
    TXT --> G2["Gemini 3.7 Flash, low<br/>price table as low/high ranges"]
    TXT --> G3["Gemini 3.7 Flash, low<br/>price table as low/high ranges"]
    TXT --> LU["gpt-5.6-luna, effort none<br/>NO price table, lean schema"]
    SYS --> G1
    SYS --> LU

    G1 --> DL{"as_completed,<br/>DEADLINE 15s"}
    G2 --> DL
    G3 --> DL
    LU --> DL
    DL -->|"late voices dropped"| CNT{"runs >= MIN_RUNS 2?"}
    CNT -->|no| FAIL["RuntimeError, run_case fails,<br/>provisional bid stands"]
    CNT -->|yes| AGG

    AGG["aggregate per item"] --> A1["p_covered = mean"]
    AGG --> A2["median = point_estimate:<br/>escalate onto the two highest voices<br/>when they disagree, else the log median"]
    AGG --> A3["sigma = sqrt(within + between), capped at 0.5"]
    AGG --> A4["stated_value if a majority states one"]
    AGG --> A5["kind, trade, cap_kind by majority vote"]
    A1 --> CAPS
    A2 --> CAPS
    A3 --> CAPS
    CAPS["apply_caps: hard cap p_covered at 0.3<br/>only for the 'no quantity' flag"] --> EST["Estimate per item"]
```

Design points that are easy to lose:

- **Ranges, not medians, in the price table.** Voices that see a median column anchor on it and
  repeat each other's mistake. Over games 1 to 17, when all three Gemini voices agreed within
  5% the median error was *larger* than when they disagreed.
- **Luna is a blind fourth voice, not a verifier.** It sees neither the price table nor the
  other voices. A verifier anchors on the answer it is shown, and two round trips break the
  latency budget.
- **The deadline is a design element.** Voices still running at 15 s are dropped and the
  aggregation goes ahead on two. Game 24 completed on three.
- **Sigma is the LLM's own interval**, `(log p90 - log p10) / (2 * 1.2816)` clamped to
  `[0.2, 0.5]`, and is not trusted per item: the charge rule no longer reads it.
- **The voices collapse by `point_estimate`, not a plain median.** A median of four with three
  correlated Gemini voices discards the fourth by construction, so disagreement escalates onto
  the two highest and an agreeing cheap line is trimmed, with the dispersion still measured
  around the voices' own centre (decision 62). This makes the deadline above change the price
  and not only the confidence: `max / min` over three voices is not the spread over four.
- **Only `no quantity` is a hard cap.** `ancillary`, `duplicate` and `preventive` are recorded
  but decide nothing; the policy and the invoice scope do.

`recall.block` attaches the same expert's earlier verdicts on this line; `lessons` appends the
last 40 verdict lines from other games. Goods get no value bounds, because the first version
anchored one game's TV on another game's TV bounds.

---

## 6. Calibration

`calibrate.py` measures the RMS error of the current prompt's unshifted medians in log space.
It does not move the median. The residual per reviewed item is `log(t / median)` at the
midpoint of the observed bracket, dropping observations that carry no price signal: a stated
value, no median, a policy cap below the median, or a coverage error rather than a price error
(`t_lo = 0` with a keyword flag, or `t_hi <= 50`). The rms of what survives is `spread`, which
is both the input to the limit rule and the floor under each estimate's sigma
(`sigma = max(sigma, min(spread, 0.5))`). The same pass normalises the LLM's free-text trade to
the bucket vocabulary.

Only reviews carrying the current `ASSESSMENT_VERSION` contribute to live calibration; passing
`None` selects all versions, for historical backtests. A stated value keeps its own sigma,
because it is a direct statement about `t`.

**Both numeric outputs are currently inert.** The measured spread is 0.71 and the limit rule
caps it at 0.22; the sigma floor is `min(0.71, 0.5) = 0.5`, which is also the sigma ceiling, so
every estimate carries sigma 0.5 and nothing that decides reads it. Kept as measurement: it is
where a recovered per-item spread would flow, and it is the headline accuracy figure in every
report. Trade normalisation, its third output, is live.

---

## 7. Pricing

Two independent decisions from the same belief. No optimisation at runtime: every branch is a
constant chosen by `backtest.py` against settled games.

```mermaid
flowchart TD
    E["calibrated Estimate"] --> UN{"whole case uninsured?<br/>every item below the 0.5 gate"}
    UN -->|yes| UNB["charge = stated_value, else median,<br/>else 175. Zero risk: t = 0 everywhere"]
    UN -->|no| M0{"median <= 0?"}
    M0 -->|yes| M0B["175 below the gate, else 0"]
    M0 -->|no| GATE{"p_covered < 0.5?"}
    GATE -->|"yes, believed uncovered"| FR["a = 1.00 * median<br/>a free fraud bet: rejected fraud costs the issuer nothing"]
    GATE -->|no| ST{"stated_value?"}
    ST -->|yes| STB["a = stated_value"]
    ST -->|no| CV["a = 1.00 * median"]
```

```mermaid
flowchart TD
    E["calibrated Estimate + own charge a"] --> L0{"median <= 0?"}
    L0 -->|yes| Z["b = 0"]
    L0 -->|no| LS{"stated_value?"}
    LS -->|yes| LSB["b = stated_value * 1.01"]
    LS -->|no| LG{"p_covered <= 2/3?"}
    LG -->|yes| Z2["b = 0<br/>rejecting beats accepting once fraud risk passes 1/3"]
    LG -->|no| LQ["b = median * exp of -spread * z at quantile 2/3 over p_covered<br/>spread capped at 0.22, so b is about 0.91 * median"]
    LQ --> CLAMP
    CLAMP["b = max(b, own charge)"] --> CEIL["b = min(b, known ceiling * 1.01)<br/>stated value or stated policy cap"]
```

**In production this collapses to `b = a`.** The clamp binds on every covered item, because
the charge is the median and the quantile always sits below it, so the quantile survives only
where a stated ceiling held the charge down. Rejecting a charge we would have sent ourselves
was never defensible, and it is worth 1,458 EUR. It is also a coupling: a high issuer estimate
mechanically raises reviewer exposure. The `p_covered >= 0.5` guard never fires here,
since `p_covered <= 2/3` returned 0 above it; it exists for `scoreboard.py`, which sweeps
`reject_below` from 0.30. `guard_limits` reapplies the known ceilings after any plugin. The
`4 x median` valuables limit and the flat 3,000 EUR cap that used to sit in this diagram are
gone (decision 58): both guessed at a ceiling the documents sometimes state outright, and
removing them moved the policy from 223,110 to 291,069 over 46 games.

| Constant | Value | Chosen by |
| --- | --- | --- |
| `CHARGE_MIN_P_COVERED` | 0.5 | Measured at 0.7 and rejected: the gain was two items straddling a bracket boundary (decision 47). |
| `UNCOVERED_CHARGE_MULT` | 1.00 | `backtest.py`, +22,215 over the current prompt's games and positive in every window; decision 61. |
| `UNCOVERED_CHARGE` | 175 | Fallback only, for an item priced at 0. |
| `COVERED_CHARGE_MULT` | 1.00 | `backtest.py`, +8,448 net over 27 games, replacing the Myerson grid. Held at 1.00 by a 5,000 EUR materiality rule. |
| `FLOOR_CHARGE` | 250 | The provisional bid. Game 11 is the only evidence: 27,234 against 21,536 for 175, on a plateau to 500. |
| `REJECT_BELOW` | 2/3 | The payoff table: wrongful rejection costs 0.5a, accepting fraud costs a. |
| `DEFAULT_SPREAD` / `SPREAD_CAP` | 0.22 | Measured limit rule, left alone deliberately (decision 45). The measured spread is 0.71, so the cap always binds. |
| `ESCALATE_*`, `TRIM_*` (in `assess.py`) | 1.4 / 2.0 / 600, 100 / 1.2 / 0.85 | `price_sweep.py`, +92,576 over games 54 to 82 when it was chosen, +81,156 over games 54 to 97 today, stated at the middle of a flat plateau (decision 62). |

---

## 8. Plugins

The production rule is the baseline; a plugin may only offer an alternative `b`. The one that
exists, `adaptive-review`, acts when wrongful-rejection penalties dominate wrongly accepted
fraud by at least 500 EUR: the full response needs two consecutive such games plus a signal in
the item's own trade and lifts `b` by `sqrt(penalty / wrong)` capped at 2.5x, while a 3% scout
capped at +50 EUR may act after one. Both touch only items with `200 <= b <= 500` and
`p_covered > 2/3`, and fade by `3 * p_covered - 2`.

`guard_limits` runs after it, always. Every activation and no-op reason lands in the run log
under `plugins`; if the controller raises, the submission stands untouched and the exception
type is recorded under `plugins.errors`.

---

## 9. Submit and containment

`provisional_submission` PUTs 250/0 per item as soon as the invoice is parsed, unless a receipt
is already on disk. The final submission is written to `out/case_NN/submission.json`, then PUT
with up to 3 attempts and backoff on 429 and 5xx. `run.py override id pos a b` rewrites that
file and resubmits every item; last write wins.

Three containment properties:

1. The provisional bid caps the worst case at the difference between 250/0 and the priced
   submission. Its charge is positive because charging is free upside; its limit is 0, because
   with no belief at all rejecting everything is the cheaper blind policy (2,663,676 EUR against
   3,313,153 for accepting everything, over reviewed games).
2. The acknowledgement is checked position by position. A partial write is a failure, not a
   silent loss.
3. `eval_ingest.record_submission` is wrapped in a bare `except`: the submission already
   succeeded and must never be undone by bookkeeping.

---

## 10. Review, the settlement reconstruction

`t` is never exposed. Everything the system learns comes from inverting the transaction feed.
`review.py` groups every row by issuer and line item and reads a verdict off each charge: no
rejected row means the team charged nothing; rejected with `amount > 0` means the reviewer paid
1.5a anyway, so `t >= a`; rejected with `amount = 0` means `t < a`. Across all teams that
brackets the truth, `t_lo` the largest fair charge and `t_hi` the smallest fraud charge. Teams
that submit nothing reject everything, which is why every nonzero charge has a rejected row to
read.

Each record joins those bounds to our own `a` and `b` from `out/runs.jsonl` (transaction
amounts are capped payouts, so the run log is authoritative), the **calibrated** estimate that
produced the submission, and every opponent charge into us. From that come `penalty_cost`
(0.5a on fair charges we rejected) and `wrong_accept_cost` (a on fraud charges we accepted).

`state/eval/items.csv` is the other half: one row per game and position with our `a`, `b` and
the features behind them, written at submit time and tracked in git because a teammate's clone
cannot rebuild it from the API.

---

## 11. The three learning loops

```mermaid
flowchart LR
    G[("out/games.jsonl")]
    G -->|"lessons: verdicts and value bounds as prompt text"| ASS["assess.py<br/>next game's prompt"]
    G -->|"current-prompt residuals -> RMS spread"| CAL["calibrate.py<br/>next game's sigma and limit"]
    G -->|"MLE over every fraud charge of every team"| ACC["accept.py<br/>field willingness to pay"]
    ACC --> BAC["backtest.py<br/>offline settlement"]
    BAC -->|"a human changes a constant"| PRI["pricing.py"]
    ASS --> SUB["submission"]
    CAL --> SUB
    PRI --> SUB
    SUB --> G
```

Two close automatically inside the play loop. The third, the field model, deliberately does
not: it feeds the offline harness and a human moves the constant. Only the prompt channel moves
a submission today; the calibration's outputs are clamped before they reach a decision (§6). A
fourth, `fit.py`'s
`Opponents` model, was removed in decision 27 and deleted; its fit was censored, skipping
exactly the rejected fraud charges needed to learn the low tail.

---

## 12. Offline harnesses

Four harnesses, plus the between-games digest. Each answers one question, and every one settles
through `accept.Field`, so a sweep and a digest can never disagree about what the field pays
for a charge above `t`.

| Harness | Question | Honest by construction because |
| --- | --- | --- |
| `backtest.py` | which pricing constant? | Bounds use the other teams only, so a policy cannot move its own yardstick. Calibration and field model are refitted excluding the scored game. An item nobody ever charged above is closed at `t_hi = 1.61 * t_lo` rather than credited half the income at any charge. |
| `price_sweep.py` | which price-selection rule? | Settles candidates exactly as `backtest.py` settles the shipped policy, and prints the estimator slope beside the money so a candidate cannot win on one and hide the other. |
| `bench.py` | which assessment prompt? | A variant sees only games strictly older than the one it prices, the cut the live path sees. Calibration is blanked, which is what its first live run would face. |
| `scoreboard.py` | what did our limit cost? | Replays `pricing.limit` itself with the knobs opened, not a copy, so the branch order and the own-charge clamp are the ones production ran. |

All four settle against what the field actually did, so every game makes them sharper. The
harnesses deleted in #34 scored against a synthetic field instead.

---

## 13. State and data layout

| Path | Tracked | Written by | Read by |
| --- | --- | --- | --- |
| `out/runs.jsonl` | no | `run.py` | `review.py`, `insights.py` |
| `out/games.jsonl` | no | `review.py` | `assess.py`, `calibrate.py`, `accept.py`, `backtest.py`, `scoreboard.py`, `reviewer_feedback.py` |
| `out/case_NN/` | no | `case.py`, `run.py` | the override path |
| `data/games.jsonl` | yes | manual snapshot | fallback when `out/games.jsonl` is absent |
| `data/runs.jsonl` | yes | manual snapshot | fallback when `out/runs.jsonl` is absent |
| `data/prices.csv` | yes | hand curated | `assess.py` |
| `state/eval/items.csv` | yes | `eval_ingest.record_submission` | later analysis |
| `cases/` | no | shared organiser folder | `case.py` |

The committed snapshots let a fresh clone run every harness; live, `out/` is the authority.
The snapshot holds 97 games and 1,132 items.

---

## 14. Configuration surface

| Variable | Read by | Effect |
| --- | --- | --- |
| `TEAM_API_KEY` | `api.py`, `eval_client.py` | Game API auth. Required to play. |
| `GEMINI_API_KEY` | `llm.py` | Gemini client. Required to assess. |
| `OPENAI_KEY` | `llm.py` | Luna voice and the Gemini fallback. |
| `C2F_TEAM` | `run.py`, `review.py`, `web.py` | Enables the between-games review loop. Without it nothing learns. |
| `C2F_MODEL` | `llm.py` | Default Gemini model, `gemini-3.7-flash`. |
| `C2F_FALLBACK_MODEL` | `llm.py` | Fallback model, `gpt-5.6-luna`. |
| `C2F_PLUGINS` | `plugins.py` | Comma-separated opt-in post-processors. Only `adaptive-review` exists. |
| `EVAL_AUTH_MODE` | `eval_client.py` | `none` or `api_key` for the undocumented transactions endpoint. |
| `NO_COLOR` | `ui.py` | Disables ANSI colour, as does a non-TTY stdout. |

---

## 15. Sharp edges

1. **The game log resolves per call, never at import.** `c2f/paths.py` exists for this: the
   play loop runs for hours and `review_finished()` creates `out/games.jsonl` partway through a
   session that started without it. Resolving at import pinned every reader to the committed
   `data/` snapshot for the whole session (decision 53).
2. **`llm.calls` is a global list.** With parallel voices, per-run call attribution mixes.
   Wall-clock seconds are measured outside and are correct; some historical call counts are not.
3. **The coverage gate is read before the stated value.** Deliberate and pinned by a test. A
   stated value says what `t` is *given* coverage; below the gate we believe `t = 0` whatever
   the papers say.
4. **`b` is a per-charge threshold, not a spend cap.** With 16 opponents, several fraud charges
   below it can still create far more than it in loss on one item. No ceiling bounds what one
   item costs us; only `b` being right does.
5. **`eval_client.TEAM` is hardcoded.** Querying another team name would pull transactions that
   do not involve us. It is not a parameter and must not become one.
6. **`play()` prints "opponent fit enabled"** when `C2F_TEAM` is set. Stale wording: the
   variable gates the review loop, and the live path fits no opponent model.

---

## 16. Verification

103 tests across 15 files pin the pricing branches and their order, extraction against real
case PDFs, the pipeline end to end with a mocked LLM, verdict reconstruction and the
walk-forward settlement, calibration's version isolation and residual filtering, the item
store, the API acknowledgement check, and that a plugin never changes `a` and never survives
raising. The regression test in `test_backtest.py` fires only when an alternative constant
gains at least 5,000 EUR, so a shallow moving argmax cannot churn a live constant.
