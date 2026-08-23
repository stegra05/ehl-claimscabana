# Architecture

How the system is put together, part by part. This is the structural reference: what each
module is, what it reads and writes, when it runs, and how the pieces connect. The maths
lives in `docs/math.md`, the rules in `docs/challenge.md`, the measured outcomes in
`docs/experiments.md`.

Read it in this order: the system map (§1) for the shape, the module inventory (§2) to find
anything, then the per-step sections (§4 to §12) for the internals of one box.

---

## 1. System map

Two machines share one belief format and one on-disk log. The live path is the only thing on
the 60 second clock; everything else is either between-games work or an offline harness.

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

The two arrows from `out/games.jsonl` back into the assessment and the calibration are the
learning story that closes by itself. §12 covers them and the third loop, which does not.

---

## 2. Module inventory

`When` is the strongest claim about a module: **clock** means it can run inside the 60 second
window, **gap** means it runs between games with a deadline, **offline** means a human starts
it.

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

Outside the package, `scripts/decrypt_cases.py` decrypts every released case zip in bulk and
renders the invoice pages, so an analysis does not have to rasterise a PDF again.

PR #34 deleted the research tooling that real games had superseded: `variants.py`,
`strategy_backtest.py`, `policy_lab.py`, `risk.py`, `monte_carlo.py`, `hmm.py`, `fit.py`,
`simulate.py`, `strategies.py`, `evaluate.py` and `bucket_estimator.py`, along with
`docs/bench.md`, `docs/predictions.md` and `docs/strategy-backtest.md`. Their measured
results are preserved in `docs/experiments.md`. `bench.py` was rebuilt afterwards against
real games and is the prompt harness in the table above.

---

## 3. Timeline of one round

The play loop is a single process that lives for the whole tournament. Its job between games
is as important as its job during one.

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

Guard rails visible in that sequence:

- `KEY_TIMEOUT_SECONDS = 45` bounds the 403 polling loop.
- `CASE_WINDOW_SECONDS = 60` is subtracted from the digest budget, so slow off-clock network
  work can never eat the submission window.
- The provisional submission is sent the moment the invoice is parsed, so a failure anywhere
  downstream costs the difference rather than everything.
- `run_case` is wrapped per game in `play`, so one failure does not end the session.

---

## 4. Step 1: intake

```mermaid
flowchart TD
    K["api.decryption_key for the game"] -->|403 loop| K
    K -->|key| Z["7z x -p{key} cases/case_NN.zip"]
    Z --> D["out/case_NN/files"]
    D --> R["case.load: rglob every file"]
    R --> P1["policy*.txt"]
    R --> P2["description*.txt"]
    R --> P3["*.pdf"]
    R --> P4["*.png / *.jpg / *.jpeg / *.webp"]
    P3 --> T["text layer, page.get_text"]
    P3 --> IMG["page renders at 110 dpi to _pages/pageN.png"]
    P1 --> C["Case"]
    P2 --> C
    T --> C
    IMG --> C
    P4 --> C
```

`Case.image_paths` holds page renders first, then case photos. Downstream code separates them
by the `_pages` marker in the path: the LLM extraction fallback wants the page renders, the
photo variants want everything else. The production assessment sends no image at all.

---

## 5. Step 2: extraction

Deterministic first, LLM only when the layout is unrecognised. The printed POS numbers are
the submission index, so getting them wrong misprices every item after the shift.

```mermaid
flowchart TD
    PDF["invoices.pdf"] --> W["PyMuPDF words with x/y per page"]
    W --> H{"header row found?<br/>POS DESCRIPTION AMOUNT UNIT<br/>or MENGE EINHEIT BESCHREIBUNG"}
    H -->|no| LLM
    H -->|yes| COL["assign each word to a column by x<br/>group rows by rounded y"]
    COL --> BODY{"row has a numeric POS?"}
    BODY -->|yes| LI["LineItem: position, description, quantity, unit"]
    BODY -->|"no, but has description text"| APP["append to the previous description"]
    BODY -->|neither| STOP["end of table"]
    LI --> NUM["_number: German 1.250,00 to 1250.0<br/>dash to quantity 0"]
    NUM --> V{"positions strictly increasing?"}
    V -->|yes| OUT["ordered LineItems"]
    V -->|no| LLM["Gemini structured call<br/>text layer + page images"]
    LLM --> CHK{"unique, all >= 1?"}
    CHK -->|yes| OUT
    CHK -->|no| ERR["ValueError"]
```

Two behaviours worth knowing:

- Gaps in the numbering are allowed, only non-increasing positions are rejected. Game 11 lost
  36,017 EUR because a strict `1..n` check rejected a legitimately gapped invoice three times.
- A dash in the quantity column parses as `0.0`, not an error. Such items are flagged
  `no quantity` later and hard-capped, because every one observed so far went unpaid.

---

## 6. Step 3: assessment

The single most valuable and most expensive step. Four blind voices answer the same question
and are aggregated by the median in log space.

```mermaid
flowchart TD
    subgraph prompt["Prompt assembly"]
        POL["policy.txt"] --> TXT
        DESC["description.txt"] --> TXT
        ITEMS["LineItems as JSON lines"] --> TXT
        REC["recall.block: the 3 most similar<br/>earlier verdicts per invoice line"] --> TXT
        LES["lessons_block: up to 40 verdicts<br/>from earlier reviewed games"] --> TXT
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
    AGG --> A2["median = point_estimate of the voice medians"]
    AGG --> A3["sigma = sqrt(within + between), capped at 0.5"]
    AGG --> A4["stated_value if a majority states one"]
    AGG --> A5["kind, trade, cap_kind by majority vote,<br/>cap = median of the stated amounts"]
    A2 --> PE1{"max voice / min voice"}
    PE1 -->|">= 1.4 and middle >= 600,<br/>or >= 2.0 below that"| PE2["escalate: geometric mean<br/>of the two HIGHEST voices"]
    PE1 -->|"<= 1.2, middle < 100,<br/>covered"| PE3["trim: 0.85 x the median"]
    PE1 -->|otherwise| PE4["the median of the log medians"]
    A1 --> CAPS
    A2 --> CAPS
    A3 --> CAPS
    CAPS["apply_caps: hard cap p_covered at 0.3<br/>only for the 'no quantity' flag"] --> EST["Estimate per item"]
```

Design points that are easy to lose:

- **The voices are collapsed by `point_estimate`, not by a plain median.** Three of the four are
  Gemini calls on the same prompt and the same price table, so a median of four is the geometric
  mean of the two middle Gemini values and the blind Luna voice can only displace one of them
  downwards. Where the voices disagree, that discards the only independent opinion, and on the
  lines we lose it is the one the expert agrees with (game 62 position 1: 1,425 / 3,500 / 3,500 /
  13,000, we sent 3,500, the expert paid at least 8,505). So a disagreement escalates onto the
  two highest voices, with a lower threshold on expensive lines because that is where the
  shrinkage is, and an agreeing cheap line is trimmed because the agreement is on a price-table
  row. Settled walk-forward at +92,576 over games 54 to 82, but one line is 56% of that; the
  honest out-of-sample figure is +1,700 a game. Decision 62, derivation in `docs/math.md` §2.0.
- **The dispersion is still measured around the voices' own centre**, not around the escalated
  point. It describes how far apart the voices are, which is what the limit rule wants.
- **Ranges, not medians, in the table.** Three Gemini calls that see a median column anchor on
  it and repeat each other's mistake. Agreement stopped being evidence: over games 1 to 17,
  when all three agreed within 5% the median error was *larger* than when they disagreed.
- **Luna is a blind fourth voice, not a verifier.** It never sees the price table and never
  sees the other voices. A verifier that sees an answer anchors on it, and two round trips
  break the latency budget.
- **The deadline is a design element.** Luna is slow on output tokens, so it answers a lean
  schema with an eight-word reason. Voices still running at 15 s are dropped and the
  aggregation goes ahead, as long as two survived.
- **Sigma comes from the LLM's own interval**, `(log p90 - log p10) / (2 * 1.2816)`, then
  clamped to `[0.2, 0.5]`. It is deliberately not trusted per item: the pricing rule no longer
  reads it for the charge.
- **Only one keyword flag is a hard cap.** `ancillary`, `duplicate` and `preventive` are
  computed and recorded, but only `no quantity` actually caps `p_covered`. The policy and the
  invoice scope, not a keyword, decide the rest.
- `last_raw` keeps every voice's own numbers, and `run.py` writes them into the run log as
  `assessment_raw`, so a later replay can reconstruct what each voice actually said.

### The lessons channel

```mermaid
flowchart LR
    G[("out/games.jsonl")] --> L["lessons(exclude_game)"]
    L --> R1["t_lo > 0 and kind=goods<br/>-> 'covered'"]
    L --> R2["t_lo > 0 and t_hi<br/>-> 'covered, expert value between X and Y'"]
    L --> R3["t_lo > 0 only<br/>-> 'covered, expert value at least X'"]
    L --> R4["any fraud verdict<br/>-> 'not paid', plus the rejected amount"]
    R1 --> B["last 40 lines into the prompt"]
    R2 --> B
    R3 --> B
    R4 --> B
```

Goods deliberately get no value bounds: goods values are item specific, and the first version
anchored one game's TV on another game's TV bounds.

---

## 7. Step 4: calibration

Calibration measures the RMS error of the current prompt's unshifted medians in log space.
It does not move the median.

```mermaid
flowchart TD
    G[("out/games.jsonl<br/>per item: median, t_lo, t_hi, kind, trade, unit")] --> RES
    RES["residual = log(t / median),<br/>midpoint of the observed bracket"] --> FILT{"drop the observation?"}
    FILT -->|"stated_value, no median,<br/>or a policy cap below the median"| DROP["dropped"]
    FILT -->|"t_lo = 0 and keyword flag or t_hi <= 50<br/>(a coverage error, not a price error)"| DROP
    FILT -->|otherwise| SP["spread = rms of residuals"]
    SP --> C["Calibration"]

    C --> APP["Calibration.apply per Estimate"]
    APP --> S3["sigma = max(sigma, min(spread, 0.5))"]
    APP --> S4["trade normalised to the bucket vocabulary"]
    S3 --> OUT
    S4 --> OUT
```

- Only reviews carrying the current `ASSESSMENT_VERSION` contribute to live calibration.
- `assessment_version=None` selects all versions for historical backtests.
- A stated value keeps its own sigma because it is a direct statement about `t`.
- `infer_trade` normalises the LLM's free-text trade against `KNOWN_TRADES`, falling back to
  regex over the description.
- `spread` is the input to the limit rule (§8) and the floor for each estimate's sigma.

**Both outputs are currently inert, and that is worth knowing before trusting this box.** The
measured spread is 0.73 while the limit rule caps it at 0.22, so the cap always wins; and the
sigma floor is `min(0.73, SIGMA_MAX) = 0.5`, which is also the sigma ceiling, so every estimate
carries sigma 0.5 and nothing downstream of `ui.py`, `web.py` and the run log reads it. The
calibration therefore measures the estimator honestly and changes no submission. It is retained
because it is the loop that would carry a recovered per-item spread, and because the number it
prints is the headline accuracy figure for every report. Trade normalisation, its other output,
is live.

---

## 8. Step 5: pricing

Two independent decisions from the same belief. No optimisation at runtime: every branch is a
constant that was chosen by `backtest.py` against settled games.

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
    STB --> CAP{"policy ceiling with a stated amount?"}
    CV --> CAP
    CAP -->|yes| CAPB["a = min(a, cap)"]
    CAP -->|"no, or the amount is unknown"| ASIS["a unchanged"]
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

**In production this collapses to `b = a`.** The `max(b, own charge)` clamp binds on every
covered item, because the charge above the gate is the median itself and the quantile always
sits below it. So `b` lands at the median, not at 0.91 of it, and the quantile only survives
where a stated ceiling has held the charge below the median. That is deliberate: rejecting a
charge we would have sent ourselves was never defensible, and it is worth 1,458 EUR of cost
over the reviewed games. It is also the coupling that the core report criticises, because a
high issuer estimate mechanically raises reviewer exposure. Two consequences worth naming: the
measured spread cannot move `b` at all (§7), and the `p_covered >= 0.5` guard on the clamp
never fires in production, because `p_covered <= 2/3` has already returned 0 above it. That
guard exists for `scoreboard.py`, which replays this function with `reject_below` swept from
0.30, and there it does fire. Do not delete it as dead code.

`guard_limits` reapplies the known ceilings *after* any plugin, so an optional post-processor
cannot accept above a stated value or a stated policy cap. It bounds the per-charge threshold,
not aggregate spend across opponents.

The `4 x median` valuables limit and the flat 3,000 EUR cap on unstated limits that used to sit
in this diagram are **gone** (decision 58). Both were shape-based guesses at a ceiling the
documents sometimes state outright; the per-item policy cap replaced them, and the replay over
46 games moved the shipped policy from 223,110 to 291,069.

### The pricing constants, and where each came from

| Constant | Value | Chosen by |
| --- | --- | --- |
| `CHARGE_MIN_P_COVERED` | 0.5 | Measured at 0.7 and rejected: the gain was two items straddling a bracket boundary (decision 47). |
| `UNCOVERED_CHARGE_MULT` | 1.00 | `backtest.py`, +22,215 over the current prompt's games and positive in every window; decision 61. |
| `UNCOVERED_CHARGE` | 175 | Fallback only, for an item priced at 0. |
| `COVERED_CHARGE_MULT` | 1.00 | `backtest.py`, +8,448 net over 27 games, replacing the Myerson grid. Held at 1.00 by a 5,000 EUR materiality rule. |
| `FLOOR_CHARGE` | 250 | The provisional bid. Game 11 is the only evidence: 27,234 against 21,536 for 175, on a plateau to 500. |
| `REJECT_BELOW` | 2/3 | The payoff table: wrongful rejection costs 0.5a, accepting fraud costs a. |
| `DEFAULT_SPREAD` / `SPREAD_CAP` | 0.22 | Measured limit rule, left alone deliberately (decision 45). The measured spread is 0.73, so the cap always binds. |
| `STATED_LIMIT_MARGIN` | 0.01 | A fair charge of exactly a known `t` must never be rejected. |
| `ESCALATE_ABOVE` / `ESCALATE_BELOW` | 1.4 / 2.0 | `price_sweep.py`, +92,576 over games 54 to 82; stated at the middle of a flat plateau (decision 62). |
| `ESCALATE_CUTOFF` / `ESCALATE_KEEP` | 600 / 2 | The band where the measured shrinkage turns, and how many voices the escalation keeps. |
| `TRIM_BELOW` / `TRIM_AGREEMENT` / `TRIM_MULT` | 100 / 1.2 / 0.85 | Agreement on a cheap line is agreement on a price-table row. Gated above the coverage gate. |

The last three rows live in `assess.py`, not `pricing.py`: they decide the number the charge
rule multiplies, and `docs/math.md` §2.0 carries the derivation.

---

## 9. Step 6: plugins

The production rule is the baseline. A plugin may only produce an alternative, and only for
`b`.

```mermaid
flowchart TD
    B["baseline Submissions from pricing.decide"] --> EN{"C2F_PLUGINS contains adaptive-review?"}
    EN -->|no| G
    EN -->|yes| H["reviewer_feedback.load_history"]
    H --> FIT["fit: look at the latest reviewed game"]
    FIT --> Q1{"penalty + wrong_accept >= 500?"}
    Q1 -->|no| NOP["uplift 1.0, reason loss_below_gate"]
    Q1 -->|yes| Q2{"penalty > wrong accepts?"}
    Q2 -->|no| NOP2["uplift 1.0, reason fraud_risk_dominates"]
    Q2 -->|yes| Q3{"2 consecutive such games?"}
    Q3 -->|no| NOP3["uplift 1.0, reason awaiting_confirmation"]
    Q3 -->|yes| UP["uplift = sqrt(penalty / wrong), capped at 2.5x"]
    UP --> APPLY
    NOP --> SCOUT
    NOP2 --> SCOUT
    NOP3 --> SCOUT
    SCOUT{"scout: one rejection-dominated game,<br/>penalty/wrong >= 1.2"} -->|yes| APPLY
    SCOUT -->|no| G
    APPLY["per item: only if 200 <= b <= 500 and p_covered > 2/3.<br/>full response needs the item's own trade to signal;<br/>otherwise scout +3%, max +50 EUR.<br/>uplift faded by 3*p_covered - 2"] --> G
    G["pricing.guard_limits, always"] --> OUT["final Submissions + report into out/runs.jsonl"]
```

Every activation and every no-op reason is written to the run log under `plugins`. If the
controller raises, the submission is left exactly as it stood and the exception type is
recorded under `plugins.errors`.

---

## 10. Step 7: submit and containment

```mermaid
flowchart TD
    IT["extracted LineItems"] --> PROV["provisional_submission: 250 / 0 per item"]
    PROV --> RC{"receipt already on disk?"}
    RC -->|yes| SKIP["skip, a real submission already stands"]
    RC -->|no| PUT1["PUT /api/games/{id}/submissions"]
    PUT1 --> WIN["pipeline continues"]
    WIN --> SUBS["final Submissions"]
    SUBS --> J["out/case_NN/submission.json"]
    SUBS --> PUT2["PUT, up to 3 attempts, backoff on 429 and 5xx"]
    PUT2 --> ACK{"acknowledged positions == submitted positions?"}
    ACK -->|no| RETRY["treated as a failure, retried"]
    ACK -->|yes| REC["out/case_NN/submission-receipt.json"]
    REC --> LOG["out/runs.jsonl record"]
    REC --> ITEMSTORE["eval_ingest.record_submission -> state/eval/items.csv"]
    H(["Human"]) -->|"run.py override id pos a b"| J
    J -->|"resubmit all items, last write wins"| PUT2
```

Containment properties:

1. The provisional bid means the worst case is the difference between 250/0 and the priced
   submission, not zero.
2. Charging is free upside for the issuer, so the provisional charge is positive; the
   provisional limit is 0, because with no belief at all rejecting everything is the cheaper
   blind policy (633,025 EUR against 902,508 for accepting everything over reviewed games).
3. The acknowledgement is checked position by position. A partial write is a failure, not a
   silent loss.
4. `eval_ingest.record_submission` is wrapped in a bare `except`: the submission already
   succeeded and must never be undone by bookkeeping.

---

## 11. Step 8: review, the settlement reconstruction

`t` is never exposed. Everything the system learns comes from inverting the transaction feed.

```mermaid
flowchart TD
    TX["GET /leaderboard/api/transactions for game and team"] --> PER["group rows by issuer and line item"]
    PER --> V{"verdict per charge"}
    V -->|"no rejected row"| ZERO["zero: the team charged nothing"]
    V -->|"rejected and amount > 0"| FAIR["fair: t >= a<br/>the reviewer paid 1.5a anyway"]
    V -->|"rejected and amount = 0"| FRAUD["fraud: t < a"]
    FAIR --> LO["t_lo = max fair charge by anyone"]
    FRAUD --> HI["t_hi = min fraud charge by anyone"]
    LO --> ITEM
    HI --> ITEM
    OWN["our own a and b from out/runs.jsonl<br/>authoritative: transaction amounts are capped payouts"] --> ITEM
    EST["our priced Estimate for that item<br/>median, sigma, p_covered, kind, trade, stated_value"] --> ITEM
    INC["every opponent charge into us,<br/>with verdict and whether we accepted"] --> ITEM
    ITEM["per-item record"] --> PEN["penalty_cost = 0.5a on fair charges we rejected"]
    ITEM --> WRO["wrong_accept_cost = a on fraud charges we accepted"]
    ITEM --> OUTG[("append to out/games.jsonl")]
    STAND["standings + performance"] --> OUTG
```

Why every charge gets a verdict: teams that submit nothing have `b = 0` and reject
everything, so every nonzero charge has at least one rejected row to read.

The record persists the **calibrated** estimate that produced the submission, not the raw one,
so later replay does not apply today's calibration to yesterday's output.

---

## 12. The three learning loops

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

Two of the three loops close automatically inside the play loop. The third, the field model,
deliberately does not: it feeds the offline harness, and a human moves the constant.

Only one of the three currently changes a submission. The lessons and recall channel does, on
every case. The calibration loop runs, measures and logs, but both of its outputs are clamped
before they reach a decision (§7). The field model reaches production only through a human. So
the system learns between games in the way that matters, through the prompt, and the two
numerical loops are instrumentation until a per-item spread is recovered.

An earlier fourth loop, `fit.py`'s `Opponents` model, was **removed from production**
(decision 27) and then deleted outright. The fit was censored: it skipped exactly the
rejected fraud charges needed to learn the low tail, and estimated a charge bias of -0.86
where the uncensored mean over all 322 incoming charges is +0.07. Note that `play()` still
prints "opponent fit enabled" when `C2F_TEAM` is set; that variable now gates the review
loop, not any fit.

---

## 13. Offline harnesses

Four harnesses, plus the between-games digest. Every one of them settles through
`accept.Field`, so a sweep and a digest can never disagree about what the field pays for a
charge above `t`.

```mermaid
flowchart TB
    G[("out/games.jsonl")]
    G --> BAC["backtest.py<br/>question: which PRICING CONSTANT?"]
    ACC["accept.py<br/>field model, fitted leave-one-out"] --> BAC
    BAC --> BACO["income / cost / net,<br/>walk forward per game"]
    G --> SWE["price_sweep.py<br/>question: which PRICE SELECTION RULE?"]
    ACC --> SWE
    SWE --> SWEO["settled money next to the slope<br/>of log a on log t"]
    G --> BEN["bench.py<br/>question: which ASSESSMENT PROMPT?"]
    BEN --> BENO["accuracy vs t_lo, and money<br/>under the shipped pricing rule"]
    G --> SCO["scoreboard.py<br/>question: what did our LIMIT cost?"]
    SCO --> SCOO["submitted b vs today's rule vs<br/>best retuning vs perfect hindsight b"]
```

### What each protects against

| Harness | Honest by construction because |
| --- | --- |
| `backtest.py` | Bounds use the other teams only, so a policy cannot move its own yardstick. Calibration and field model are refitted excluding the scored game. An item nobody ever charged above is closed at `t_hi = 1.61 * t_lo` rather than credited half the income at any charge. |
| `price_sweep.py` | Settles candidates exactly as `backtest.py` settles the shipped policy: walk-forward, brackets from the other teams, `r(a)` fitted on the other games. Prints the estimator slope beside the money so a candidate cannot win on one and hide the other. |
| `bench.py` | A prompt variant sees only games strictly older than the one it prices, the same cut the live path sees. Calibration is blanked, because a candidate prompt has no played outcomes yet, which is also what its first live run would face. |
| `scoreboard.py` | Replays `pricing.limit` itself with the knobs opened, not a copy, so the branch order, the policy ceiling and the own-charge clamp are the ones production ran. Savings are measured against the replay, never against the submitted `b`. |

All four exist for the same reason the rest was deleted: they settle against what the field
actually did, so every game makes them sharper. The deleted harnesses either scored against a
synthetic field or gated research policies that never passed their own promotion gate. Their
results are in `docs/experiments.md`.

The pitch dashboard (`web.py`, `web/`) is not a harness and nothing on the clock reads it. It
is documented in the README.

---

## 14. The tracked item record

What survives of the evaluation pipeline is one tracked CSV written at submit time.

```mermaid
flowchart LR
    SUB["a real, non-dry submission"] --> REC["eval_ingest.record_submission"]
    REC --> IS[("state/eval/items.csv<br/>one row per game and position:<br/>bucket_id, our_a, our_b, features")]
    REV["review.py record"] --> SUMM["eval_ingest.summarize_pricing<br/>per item: was our a too high, was our b too low"]
```

`state/eval/` is tracked in git, unlike `out/`. The item record is written on the machine
that played, and a teammate's clone cannot reconstruct it from the API, so it travels with
the repo. `features["median"]` in particular is the per-item heuristic any later analysis
would measure the field against, so an item recorded without it carries no signal.

`summarize_pricing` consumes `review.py`'s already-validated per-item record rather than
re-deriving verdicts: telling a wrongly accepted fraud charge from a correctly accepted fair
one needs every other team's transactions, not just our own team-scoped rows.

The bucket estimator that used to sit on top of this, folding a scale-free
`log(field amount / our median)` correction per trade, was deleted by #34. It never fed a
live decision, and its own docstring said nothing should be trained on it until that
fair-versus-fraud ambiguity was resolved.

---

## 15. State and data layout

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

The committed snapshots are the fallback so a fresh clone can run every harness. Live,
`out/` is the authority. The snapshot currently holds 27 games and 320 items.

---

## 16. Configuration surface

| Variable | Read by | Effect |
| --- | --- | --- |
| `TEAM_API_KEY` | `api.py`, `eval_client.py` | Game API auth. Required to play. |
| `GEMINI_API_KEY` | `llm.py` | Gemini client. Required to assess. |
| `OPENAI_KEY` | `llm.py` | Luna voice and the Gemini fallback. |
| `C2F_TEAM` | `run.py`, `review.py` | Enables the between-games review loop. Without it nothing learns. |
| `C2F_MODEL` | `llm.py` | Default Gemini model, `gemini-3.7-flash`. |
| `C2F_FALLBACK_MODEL` | `llm.py` | Fallback model, `gpt-5.6-luna`. |
| `C2F_PLUGINS` | `plugins.py` | Comma-separated opt-in post-processors. Only `adaptive-review` exists. |
| `EVAL_AUTH_MODE` | `eval_client.py` | `none` or `api_key` for the undocumented transactions endpoint. |
| `NO_COLOR` | `ui.py` | Disables ANSI colour, as does a non-TTY stdout. |

Every variable in that table is read somewhere in `c2f/`. `C2F_PRICING` and
`C2F_OPPONENT_MODEL` appear in older docs; the policies they selected have been deleted.

---

## 17. Sharp edges

Structural facts that surprise people reading the code for the first time.

1. **The game log resolves per call, never at import.** `c2f/paths.py` exists for this: the
   play loop runs for hours and `review_finished()` creates `out/games.jsonl` partway through
   a session that started without it. Resolving at import used to pin every reader to the
   committed `data/` snapshot for the whole session (decision 53).
2. **`llm.calls` is a global list.** `run_case` drains it at the start and end, but with
   parallel voices, per-run call attribution mixes. Wall-clock seconds are measured outside
   and are correct; call counts in some historical records are inflated.
3. **The coverage gate is read before the stated value.** Deliberate, and pinned by a test. A
   stated value says what `t` is *given* coverage; below the gate we believe `t = 0` whatever
   the papers say.
4. **`b` is a per-charge threshold, not a spend cap.** With 16 opponents, one line can accept
   16 separate fraud charges, each below `b` and each paid in full. No ceiling anywhere in the
   system bounds what a single item costs us as reviewer; only `b` being right does.
5. **`eval_client.TEAM` is hardcoded.** Querying with another team name would pull
   transactions that do not involve us. It is not a parameter and must not become one.
6. **`play()` prints "opponent fit enabled"** when `C2F_TEAM` is set. That is stale wording:
   the variable gates the review loop, and the live path fits no opponent model.
7. **The `assess` deadline can silently reduce the ensemble.** Two surviving voices are enough.
   Game 24 completed on three. With the escalation rule this now also changes the price, not
   only the confidence: `max / min` over three voices is not the spread over four.
8. **The calibration changes nothing today.** Both of its outputs are clamped before they reach
   a decision (§7). It is measurement, not control, until a per-item spread is recovered.

---

## 18. Verification

103 tests across 15 files, all passing. What they actually pin down:

| Area | Files | What is pinned |
| --- | --- | --- |
| Pricing rules | `test_pricing.py` | Gate ordering, stated value, the policy ceiling on both `a` and `b`, the own-charge clamp. |
| Voice aggregation | `test_point_estimate.py` | The escalation thresholds either side of the cutoff, the coverage-gated trim, the boundary cases. |
| Verdict retrieval | `test_recall.py` | Similarity cut, unit compatibility, goods lines withholding the amount, games strictly older only. |
| Extraction | `test_invoice.py` | Synthetic and real case 0 PDFs, German numbers, dash quantities, wrapped descriptions. |
| Pipeline | `test_pipeline.py`, `test_wait_for_key.py` | End to end with a mocked LLM, including the provisional bid and position gaps; the bounded 403 poll. |
| Settlement | `test_review.py`, `test_backtest.py` | Verdict reconstruction, bracket handling, the walk-forward settlement. |
| Calibration | `test_calibrate.py` | Unshifted medians, version isolation, cap and residual filtering. |
| Item record | `test_eval_client.py`, `test_eval_ingest.py` | Pagination bounds, schema validation, the tracked item store. |
| Plugins | `test_plugins.py`, `test_reviewer_feedback.py` | The controller never changes `a`, never creates exposure, and a raising plugin leaves the baseline. |
| Scoreboard | `test_scoreboard.py` | The digest reproduces `review.py`'s own cost totals. |
| API | `test_api.py` | Payload shape and the acknowledgement check. |

The regression test in `test_backtest.py` only fires when an alternative constant gains at
least 5,000 EUR, matching the materiality standard in decision 55, so a shallow moving argmax
does not churn a live constant.

---

## 19. Where to go next

- Index of every document: `docs/README.md`
- Measured outcomes of every experiment: `docs/experiments.md`
- Why each decision was taken: `docs/decisions.md`
- Game-by-game narrative: `docs/evaluation.md`, then the round-by-round analyses in `docs/reports/`
- Derivations: `docs/math.md`

`docs/bench.md`, `docs/predictions.md` and `docs/strategy-backtest.md` were deleted with the
tooling they described; their results live on in `docs/experiments.md`.
