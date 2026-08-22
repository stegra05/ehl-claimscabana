# Architecture

How the system is put together, part by part. This is the structural reference: what each
module is, what it reads and writes, when it runs, and how the pieces connect. The maths
lives in `docs/math.md`, the rules in `docs/challenge.md`, the measured outcomes in
`docs/experiments.md`.

Read it in this order: the system map (§1) for the shape, the module inventory (§2) to find
anything, then the per-step sections (§4 to §12) for the internals of one box.

---

## 1. System map

Three separate machines share one belief format and one on-disk log. The live path is the
only thing on the 60 second clock; everything else is either between-games work or offline
research.

```mermaid
flowchart TB
    subgraph live["A. Live case path, on the clock, target under 20s"]
        direction LR
        RUN["run.py<br/>orchestrator"]
        CASE["case.py<br/>decrypt + load"]
        INV["invoice.py / extract.py<br/>line items"]
        ASS["assess.py + llm.py<br/>4 blind voices"]
        CAL["calibrate.py<br/>apply shifts"]
        PRI["pricing.py<br/>a and b"]
        PLG["plugins.py<br/>opt-in post-processors"]
        API["api.py<br/>PUT submission"]
        RUN --> CASE --> INV --> ASS --> CAL --> PRI --> PLG --> API
    end

    subgraph between["B. Between games, off the clock"]
        direction LR
        REV["review.py<br/>reconstruct verdicts and t bounds"]
        SCO["scoreboard.py<br/>cost digest + limit sweep"]
        ING["eval_ingest.py<br/>bucket ingestion, manual"]
    end

    subgraph offline["C. Offline harnesses, never in the window"]
        direction LR
        BEN["bench.py + variants.py<br/>assessment strategies"]
        BAC["backtest.py + accept.py<br/>pricing constants"]
        SBT["strategy_backtest.py<br/>robust strategy replay"]
        LAB["policy_lab.py + risk.py<br/>promotion gates"]
        SIM["simulate.py + strategies.py<br/>synthetic tournament"]
        EVA["evaluate.py<br/>synthetic cases, known t"]
    end

    subgraph state["D. State"]
        direction LR
        RUNS[("out/runs.jsonl<br/>every run, full detail")]
        GAMES[("out/games.jsonl<br/>settled games, item verdicts")]
        PRICES[("data/prices.csv<br/>market price table")]
        EVALST[("state/eval/*<br/>tracked bucket + item store")]
    end

    ZIP[("cases/case_NN.zip<br/>encrypted")] --> CASE
    API --> GAMEAPI[("Game API")]
    GAMEAPI --> RUN
    LB[("Leaderboard API")] --> REV
    PRICES --> ASS
    GAMES --> ASS
    GAMES --> CAL
    API --> RUNS
    API --> ING
    REV --> GAMES
    ING --> EVALST
    GAMES --> BEN
    GAMES --> BAC
    GAMES --> SBT
    GAMES --> LAB
    GAMES --> SCO
    RUNS --> SBT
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
| `llm.py` | clock | One structured call. Gemini first with retries, OpenAI as fallback. Meters every call. |
| `calibrate.py` | clock | Fits median shifts and the spread from reviewed games, applies them to the raw estimates. |
| `pricing.py` | clock | `Estimate` to `Submission`: the charge rule, the limit rule, the tail guard. |
| `plugins.py` | clock | Opt-in post-processors around an unchanged production policy, gated by `C2F_PLUGINS`. |
| `reviewer_feedback.py` | clock | The one plugin: a bounded reviewer-limit controller. Only touches `b`. |
| `models.py` | clock | Pydantic contracts: `LineItem`, `Case`, `Estimate`, `Opponents`, `Submission`, `ValueScenario`. |
| `ui.py` | clock | Terminal formatting: rules, step timings, the pricing table, reasoning. |
| `eval_ingest.record_submission` | clock | Passive post-submit logging into the tracked item store. |
| `review.py` | gap | Reconstructs per-item verdicts and `t` bounds from the leaderboard into `out/games.jsonl`. |
| `scoreboard.py` | gap | Post-game digest: where the money went, and what the acceptance limit cost. Deadline-aware. |
| `eval_ingest.ingest_game` | offline | Folds one settled game's transactions into the bucket estimator. Manual by design. |
| `eval_client.py` | offline | Paginated, defensive client for the undocumented transactions endpoint. |
| `bucket_estimator.py` | offline | Scale-free per-bucket correction store, item store, transaction log. |
| `accept.py` | offline | Maximum-likelihood model of how much of a charge above `t` the field pays. |
| `bench.py` | offline | Scores assessment strategies against reviewed games with the real field as opponent. |
| `variants.py` | offline | The 22 assessment strategies `bench.py` can run. |
| `backtest.py` | offline | Settles a candidate `a`/`b` against the charges the field actually sent and received. |
| `strategy_backtest.py` | offline | Walk-forward replay of the robust strategy candidates through the settled games. |
| `policy_lab.py` | offline | Walk-forward laboratory plus promotion gates for research policies. |
| `risk.py` | offline | Contextual residual correction with a conformal radius and an OOD score. |
| `monte_carlo.py` | offline | Quasi-Monte Carlo pricing over the full posterior, plus a CVaR-aware robust variant. |
| `hmm.py` | offline | Two-state Gaussian HMM over per-game opponent fits, with a walk-forward guard. |
| `fit.py` | offline | Fits the `Opponents` model from leaderboard transactions. No longer on the live path. |
| `simulate.py` | offline | Round-robin synthetic tournament of pricing rules against a mixed field. |
| `strategies.py` | offline | Naive pricing benchmarks for the simulator. |
| `evaluate.py` | offline | Accuracy test on generated cases where `t` is known by construction. |
| `insights.py` | offline | Latency and token summary per model and call from the run log. |
| `scripts/analyze_games.py` | offline | One-off games 1 to 5 analysis that produced `data/report.json`. Superseded by `review.py`. |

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
    AGG --> A2["median = exp of the MEDIAN of log medians"]
    AGG --> A3["sigma = sqrt(within + between), capped at 0.5"]
    AGG --> A4["stated_value if a majority states one"]
    AGG --> A5["kind and trade by majority vote"]
    A1 --> CAPS
    A2 --> CAPS
    A3 --> CAPS
    CAPS["apply_caps: hard cap p_covered at 0.3<br/>only for the 'no quantity' flag"] --> EST["Estimate per item"]
```

Design points that are easy to lose:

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
  `assessment_raw`. That is what makes `strategy_backtest.py`'s scenario replay possible.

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

The assessment is systematically wrong, and the direction depends on what kind of line it is.
Calibration is a hierarchy of median shifts in log space, fitted on the reviewed games.

```mermaid
flowchart TD
    G[("out/games.jsonl<br/>per item: median, t_lo, t_hi, kind, trade, unit")] --> RES
    RES["residual = log(t / median),<br/>midpoint of the observed bracket"] --> FILT{"drop the observation?"}
    FILT -->|"stated_value, or no median"| DROP["dropped"]
    FILT -->|"t_lo = 0 and keyword flag or t_hi <= 50<br/>(a coverage error, not a price error)"| DROP
    FILT -->|otherwise| BUCK["bucket the residual"]
    BUCK --> K["by kind: service / goods<br/>needs 5 observations"]
    BUCK --> T["by trade<br/>needs 3, shrunk towards kind"]
    BUCK --> U["by trade x unit class<br/>needs 3, shrunk towards trade"]
    K --> C["Calibration"]
    T --> C
    U --> C
    RES --> SP["spread = rms of the centred residuals"]
    SP --> C

    C --> APP["Calibration.apply per Estimate"]
    APP --> S1["lookup order: trade x unit, then trade, then kind"]
    S1 --> S2["median *= exp(shift)"]
    S1 --> S3["sigma = max(sigma, min(spread, 0.5))"]
    S1 --> S4["trade normalised to the bucket vocabulary"]
    S2 --> OUT["calibrated Estimate"]
    S3 --> OUT
    S4 --> OUT
```

- Shrinkage is `lambda = n / (n + 3)` towards the level above, so a thin bucket cannot swing
  on two observations.
- Shifts are clamped to `+-0.8` in log space.
- A stated value is never shifted. It is a statement about `t` itself.
- `infer_trade` normalises the LLM's free-text trade against `KNOWN_TRADES`, falling back to
  regex over the description. Labels outside that vocabulary (`elektro`, `trockenbau`,
  `allgemein`) bucket to nothing and get the kind-level shift only.
- `spread` is the input to the limit rule (§8) and the floor for each estimate's sigma.

There is a second, parallel implementation: `censored_shift` / `calibration_from_samples`
fits an interval-censored normal by maximum likelihood instead of taking a midpoint median.
It is fully wired into `strategy_backtest.py` and **not** used in production, because it
regressed out of sample (§13).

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
    GATE -->|"yes, believed uncovered"| FR["a = 0.75 * median<br/>a free fraud bet: rejected fraud costs the issuer nothing"]
    GATE -->|no| ST{"stated_value?"}
    ST -->|yes| STB["a = stated_value"]
    ST -->|no| CV["a = 1.00 * median"]
```

```mermaid
flowchart TD
    E["calibrated Estimate + own charge a"] --> L0{"median <= 0?"}
    L0 -->|yes| Z["b = 0"]
    L0 -->|no| LS{"stated_value?"}
    LS -->|yes| LSB["b = stated_value * 1.01<br/>exempt from the flat cap"]
    LS -->|no| LG{"p_covered <= 2/3?"}
    LG -->|yes| Z2["b = 0<br/>rejecting beats accepting once fraud risk passes 1/3"]
    LG -->|no| LV{"trade = wertsachen_kunst?"}
    LV -->|yes| LVB["b = 4 * median"]
    LV -->|no| LQ["b = median * exp of -spread * z at quantile 2/3 over p_covered<br/>spread capped at 0.22, so b is about 0.91 * median"]
    LVB --> CLAMP
    LQ --> CLAMP
    CLAMP["b = max(b, own charge) when p_covered >= 0.5"] --> TAIL["b = min(b, 3000)"]
```

The `max(b, own charge)` clamp binds on every covered item now that the charge is the median
itself, so `b` lands at the median rather than 0.91 of it. That is deliberate: rejecting a
charge we would have sent ourselves was never defensible, and it is worth 1,458 EUR of cost
over the reviewed games. It is also the coupling that the core report criticises, because a
high issuer estimate mechanically raises reviewer exposure.

`guard_limits` reapplies the 3,000 EUR tail invariant *after* any plugin, so an optional
post-processor cannot widen the tail.

### The pricing constants, and where each came from

| Constant | Value | Chosen by |
| --- | --- | --- |
| `CHARGE_MIN_P_COVERED` | 0.5 | Measured at 0.7 and rejected: the gain was two items straddling a bracket boundary (decision 47). |
| `UNCOVERED_CHARGE_MULT` | 0.75 | `backtest.py`, +36,878 income over 100 items below the gate, 23 of 27 LOO folds. |
| `UNCOVERED_CHARGE` | 175 | Fallback only, for an item priced at 0. |
| `COVERED_CHARGE_MULT` | 1.00 | `backtest.py`, +8,448 net over 27 games, replacing the Myerson grid. Held at 1.00 by a 5,000 EUR materiality rule. |
| `FLOOR_CHARGE` | 250 | The provisional bid. Game 11 is the only evidence: 27,234 against 21,536 for 175, on a plateau to 500. |
| `REJECT_BELOW` | 2/3 | The payoff table: wrongful rejection costs 0.5a, accepting fraud costs a. |
| `DEFAULT_SPREAD` / `SPREAD_CAP` | 0.22 | Measured limit rule, left alone deliberately (decision 45). |
| `VALUABLES_LIMIT_MULT` | 4.0 | Worth 25,654 EUR over reviewed games, and the single largest live loss (game 27). |
| `MAX_UNSTATED_LIMIT` | 3,000 | Circuit breaker after game 27. Retrospective: the gain is that one game. |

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
    G -->|"residuals -> kind / trade / trade x unit shifts + spread"| CAL["calibrate.py<br/>next game's medians and limit"]
    G -->|"MLE over every fraud charge of every team"| ACC["accept.py<br/>field willingness to pay"]
    ACC --> BAC["backtest.py / bench.py<br/>offline settlement"]
    BAC -->|"a human changes a constant"| PRI["pricing.py"]
    ASS --> SUB["submission"]
    CAL --> SUB
    PRI --> SUB
    SUB --> G
```

Two of the three loops close automatically inside the play loop. The third, the field model,
deliberately does not: it feeds the offline harnesses, and a human moves the constant.

`fit.py` and the `Opponents` model are a fourth loop that was **removed from production**
(decision 27). The fit was censored, it skipped exactly the rejected fraud charges needed to
learn the low tail, and it estimated a charge bias of -0.86 where the uncensored mean over all
322 incoming charges is +0.07. `Opponents` now only feeds the simulator and the Monte Carlo
research policy. Note that `play()` still prints "opponent fit enabled" when `C2F_TEAM` is
set; that variable now gates the review loop, not any fit.

---

## 13. Offline harnesses

Five harnesses that answer different questions. They share `out/games.jsonl` and, wherever
income depends on the field paying a charge above `t`, they share `accept.Field` so that a
benchmark and a sweep can never disagree about what the field pays.

```mermaid
flowchart TB
    G[("out/games.jsonl")]
    R[("out/runs.jsonl")]

    G --> BEN["bench.py<br/>question: which ASSESSMENT?"]
    VAR["variants.py<br/>22 strategies"] --> BEN
    BEN --> BENO["net per game per variant,<br/>raw and leave-one-out calibrated"]

    G --> BAC["backtest.py<br/>question: which PRICING CONSTANT?"]
    ACC["accept.py<br/>field model, fitted leave-one-out"] --> BAC
    BAC --> BACO["income / cost / net,<br/>walk forward per game"]

    G --> SCO["scoreboard.py<br/>question: what did our LIMIT cost?"]
    SCO --> SCOO["submitted b vs today's rule vs<br/>best retuning vs perfect hindsight b"]

    G --> SBT["strategy_backtest.py<br/>question: do the ROBUST candidates hold up?"]
    R --> SBT
    SBT --> SBTO["expanding walk-forward + fixed holdout,<br/>3 fraud sensitivities, cap sweep"]

    G --> LAB["policy_lab.py<br/>question: may a research policy be PROMOTED?"]
    RISK["risk.py"] --> LAB
    MC["monte_carlo.py"] --> LAB
    LAB --> LABO["Gate per candidate: promoted or not"]

    SIM["simulate.py + strategies.py<br/>synthetic tournament"] --> SIMO["net per matchup-item"]
    EVA["evaluate.py<br/>generated cases, t known"] --> EVAO["coverage accuracy, price bias,<br/>interval calibration"]
```

### What each harness protects against

| Harness | Honest by construction because |
| --- | --- |
| `bench.py` | Bounds come from the field; the unresolved zone between `t_lo` and `t_hi` is log-linear, not a flat half; items nobody ever charged are closed at `t_lo * ratio` instead of crediting any charge. |
| `backtest.py` | Bounds use the other teams only, so a policy cannot move its own yardstick. Calibration and field model are refitted excluding the scored game. |
| `scoreboard.py` | Replays `pricing.limit` itself with the knobs opened, not a copy, so the valuables branch, the branch order and the own-charge clamp are the ones production ran. Savings are measured against the replay, never against the submitted `b`. |
| `strategy_backtest.py` | Reviewer cost is exact from real verdicts. Issuer income is not identifiable, so it reports a proven-fair lower bound plus three fraud sensitivities, labelled as sensitivities and not confidence bounds. |
| `policy_lab.py` | Strictly walk-forward: game `g` fits only on games before `g`. No credit for speculative fraud income. Promotion needs 4 games, 20 items, a positive 80% lower bound, a 60% win rate, and no large drawdown. |
| `simulate.py` | Each team draws from a stream keyed by its own name, so a result does not depend on field position. Coverage beliefs are calibrated posteriors, which is the optimistic case for any policy reasoning about coverage doubt. |

### The promotion gate

```mermaid
flowchart LR
    H[("reviewed history")] --> W["for each game from the 4th on:<br/>train = every earlier game"]
    W --> B["baseline = pricing.decide on calibrated estimates"]
    W --> A["candidates: contextual, robust_mc,<br/>contextual_robust, adaptive_review"]
    A --> ENV["safety_envelope:<br/>never create exposure where the baseline chose 0,<br/>charge within -30% / +10%, limit never raised"]
    ENV --> S["score(game): proven-fair income only,<br/>exact reviewer cost"]
    B --> S
    S --> GT{"4+ games, 20+ items,<br/>t-lower bound at 80% > 0,<br/>win rate >= 0.6,<br/>drawdown ok,<br/>4+ activations"}
    GT -->|yes| P["promoted, still needs a human PR"]
    GT -->|no| N["no_reliable_gain / insufficient_*"]
```

The report is evidence, never a live switch. Nothing in `policy_lab.py`, `risk.py`,
`monte_carlo.py` or `hmm.py` is imported by the submission path.

> **Provenance of this section.** `c2f/policy_lab.py`, `c2f/risk.py` and
> `c2f/monte_carlo.py` were merged from `origin/main` (#32) and every conflict was resolved
> in favour of that side, so what is described here is the upstream version: the
> `safety_envelope`, the `adaptive_review` candidate, the activation-count gate, a `_p_fair`
> that gives no credit above `t_lo`, and a `RiskModel` that fits residuals net of the existing
> calibration with an asymmetric shift cap of +10% up and -30% down.

---

## 14. The evaluation and bucket pipeline

A second, independently designed state machine, tracked in git rather than in `out/`. It runs
strictly off the clock.

```mermaid
flowchart TD
    SUB["a real, non-dry submission"] --> REC["record_submission"]
    REC --> IS[("state/eval/items.csv<br/>one row per game and position:<br/>bucket_id, our_a, our_b, features")]
    LB["leaderboard transactions, paginated"] --> IG["ingest_game, MANUAL"]
    IS --> IG
    IG --> SKIP{"item known in the item store<br/>with a usable median?"}
    SKIP -->|no| DROP["skipped, never fabricated"]
    SKIP -->|yes| TL[("state/eval/transactions.csv<br/>raw rows + our median")]
    SKIP -->|yes| RAT["ratio = field amount / our median<br/>only rows where ANOTHER team issued and we reviewed"]
    RAT --> MED["one observation per bucket per game:<br/>median of this game's ratios"]
    MED --> BS[("state/eval/buckets.csv<br/>shrunk mean and spread of log ratio")]
    IG --> ID[("state/eval/ingested_games.json<br/>idempotency")]
```

Why it stores a ratio and not a price: a bucket is a trade, so it pools a 40 EUR touch-up and
a 3,000 EUR repaint. `log(field amount / our median)` is scale-free, so both contribute to the
same correction. The prior mean is 0, meaning "the field agrees with us", so an unobserved
bucket applies no correction.

Three properties that are load-bearing:

- **Idempotent.** `ingested_games.json` is checked first. A dry run against fixtures
  deliberately does not mark a game ingested.
- **One observation per bucket per round.** `TransactionLog.market_ratios()` sees the whole
  history and is deliberately not used for the update: re-medianing every past round into what
  the shrinkage treats as one fresh data point would double count history.
- **Not wired into `play()`.** The fetch is unbounded paginated network work with no cap. The
  play loop's comment says so explicitly.

Standing caveat recorded in the module: a row where we accepted with `amount > 0` is ambiguous
between a correctly accepted fair charge and a wrongly accepted fraud charge. Telling them
apart needs every other team's transactions, which is exactly what `review.py` pulls. Until
that is resolved, nothing should be trained on this estimator's output. Its output is
currently consumed by nothing on the live path.

---

## 15. State and data layout

| Path | Tracked | Written by | Read by |
| --- | --- | --- | --- |
| `out/runs.jsonl` | no | `run.py` | `review.py`, `insights.py`, `strategy_backtest.py`, `fit.py` |
| `out/games.jsonl` | no | `review.py` | `assess.py`, `calibrate.py`, `accept.py`, `bench.py`, `backtest.py`, `scoreboard.py`, `policy_lab.py`, `strategy_backtest.py`, `reviewer_feedback.py` |
| `out/case_NN/` | no | `case.py`, `run.py` | `bench.py` |
| `out/bench/<variant>/<game>_<rep>.json` | no | `bench.py` | `bench.py --report` |
| `out/synthetic/` | no | `evaluate.py` | `evaluate.py` |
| `data/games.jsonl` | yes | manual snapshot | fallback when `out/games.jsonl` is absent |
| `data/runs.jsonl` | yes | manual snapshot | fallback when `out/runs.jsonl` is absent |
| `data/prices.csv` | yes | hand curated | `assess.py`, `evaluate.py` |
| `data/report.json` | yes | `scripts/analyze_games.py` | nothing, historical |
| `state/eval/items.csv` | yes | `eval_ingest.record_submission` | `eval_ingest.ingest_game` |
| `state/eval/buckets.csv` | yes | `eval_ingest.ingest_game` | nothing on the live path yet |
| `state/eval/transactions.csv` | yes | `eval_ingest.ingest_game` | later analysis |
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

`C2F_PRICING` and `C2F_OPPONENT_MODEL` appear in the README and in older docs. **They are no
longer read anywhere in `c2f/`.** Monte Carlo pricing and the HMM forecast are reachable only
through the offline harnesses and the tests.

---

## 17. Sharp edges

Structural facts that surprise people reading the code for the first time.

1. **Two different ways of resolving the game log.** `accept.py` and `scoreboard.py` resolve
   `out/games.jsonl` per call, precisely because the play loop runs for hours and
   `review_finished()` creates that file partway through. `assess.py`, `calibrate.py`,
   `bench.py`, `review.py` (`RUNS`), `fit.py` and `insights.py` resolve it once at import. In a
   session that starts with no `out/games.jsonl`, those modules stay pinned to the committed
   `data/` snapshot for the whole session.
2. **`llm.calls` is a global list.** `run_case` drains it at the start and end, but with
   parallel voices, per-run call attribution mixes. Wall-clock seconds are measured outside
   and are correct; call counts in some historical records are inflated.
3. **The coverage gate is read before the stated value.** Deliberate, and pinned by a test. A
   stated value says what `t` is *given* coverage; below the gate we believe `t = 0` whatever
   the papers say.
4. **`b` is a per-charge threshold, not a spend cap.** With 16 opponents, several fraud
   charges below 3,000 EUR can still create far more than 3,000 EUR of loss on one item.
5. **`eval_client.TEAM` is hardcoded.** Querying with another team name would pull
   transactions that do not involve us. It is not a parameter and must not become one.
6. **`play()` prints "opponent fit enabled"** when `C2F_TEAM` is set. That is stale wording:
   the variable gates the review loop, and the live path fits no opponent model.
7. **The `assess` deadline can silently reduce the ensemble.** Two surviving voices are enough.
   Game 24 completed on three.

---

## 18. Verification

112 tests across 19 files, all passing. What they actually pin down:

| Area | Files | What is pinned |
| --- | --- | --- |
| Pricing rules | `test_pricing.py` (13) | Gate ordering, stated value, valuables branch, the own-charge clamp, the tail guard. |
| Extraction | `test_invoice.py` (4) | Synthetic and real case 0 PDFs, German numbers, dash quantities, wrapped descriptions. |
| Pipeline | `test_pipeline.py` (7) | End to end with a mocked LLM. |
| Settlement | `test_review.py` (2), `test_backtest.py` (9) | Verdict reconstruction, bracket handling, the walk-forward settlement. |
| Calibration | `test_calibrate.py` (2) | Shift hierarchy and residual filtering. |
| Field model | (via `test_backtest.py`) | The fitted acceptance curve feeding the harnesses. |
| Eval pipeline | `test_eval_client.py` (11), `test_eval_ingest.py` (16) | Pagination bounds, schema validation, idempotency, bucket updates, fixture replay. |
| Research policies | `test_monte_carlo.py` (6), `test_hmm.py` (5), `test_risk.py` (5), `test_policy_lab.py` (6), `test_strategy_backtest.py` (3) | Determinism, the fallbacks when data is thin, and that the gates refuse. |
| Plugins | `test_plugins.py` (4), `test_reviewer_feedback.py` (6) | The controller never changes `a`, never creates exposure, and a raising plugin leaves the baseline. |
| Scoreboard | `test_scoreboard.py` (5) | The digest reproduces `review.py`'s own cost totals. |
| Opponents / simulator | `test_fit.py` (3), `test_simulate.py` (2) | Parameter recovery on synthetic fields. |
| API | `test_api.py` (2) | Payload shape and the acknowledgement check. |

The regression test in `test_backtest.py` only fires when an alternative constant gains at
least 5,000 EUR, matching the materiality standard in decision 55, so a shallow moving argmax
does not churn a live constant.

---

## 19. Where to go next

- Measured outcomes of every experiment: `docs/experiments.md`
- Why each decision was taken: `docs/decisions.md`
- Game-by-game narrative: `docs/evaluation.md` and `docs/core-model-strategy-run-report.md`
- Derivations: `docs/math.md`
- Assessment benchmark detail: `docs/bench.md`
- Research policies and their failure modes: `docs/predictions.md`
