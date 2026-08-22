# Architecture

One process, one case at a time, well under the 60 second window. Every box below maps to
one module in `c2f/`. Math in `docs/math.md`, rules in `docs/challenge.md`.

## 1. End-to-end flow

```mermaid
flowchart LR
    API[(Game API)] -->|key| IN[1. Intake<br/>case.py]
    ZIP[(case_NN.zip)] --> IN
    IN --> EX[2. Extraction<br/>invoice.py / extract.py]
    EX --> AS[3. Assessment<br/>assess.py]
    PT[(data/prices.csv)] --> AS
    LLM{{Gemini 3.7 Flash<br/>llm.py}} --> AS
    AS --> PR[4. Pricing<br/>pricing.py]
    OPP[(Opponents model)] --> PR
    PR --> SUB[5. Submit<br/>api.py]
    SUB --> API
    SUB --> LOG[(out/runs.jsonl)]
    LB[(Leaderboard API)] --> FIT[6. Learning<br/>fit.py]
    LOG --> FIT
    FIT --> OPP
    H([Human]) -.->|override| SUB
```

Per case: decrypt (0.1 s), parse the invoice table (0 s, no LLM), one Gemini call for
coverage and price (7 to 15 s), closed-form pricing (ms), PUT submission. Measured on the
test case: 7.5 s best, 15 s with a 503 retry, about 1.9k tokens.

## 2. Intake (`run.py`, `case.py`, `api.py`)

```mermaid
sequenceDiagram
    participant P as play loop
    participant G as Game API
    participant F as filesystem
    P->>G: GET /api/games/list
    G-->>P: ids + start_time
    P->>P: sleep until start_time
    loop until 200
        P->>G: GET /api/games/{id}/key
        G-->>P: 403 before start, then decryption_key
    end
    P->>F: 7z x -p{key} cases/case_NN.zip -> out/case_NN/files
    P->>F: read policy.txt, description.txt
    P->>F: invoices.pdf -> text layer + page PNGs (PyMuPDF)
    P->>F: collect photos (*.png, *.jpg)
    P-->>P: Case(policy, description, invoice_text, invoice_pdf, image_paths)
```

## 3. Extraction (`invoice.py`, fallback `extract.py`)

The invoices are generated PDFs with a fixed ITEMS table. The deterministic parser is the
primary path; the LLM is only used when the layout is not recognised.

```mermaid
flowchart TD
    PDF[invoices.pdf] --> W[words with x/y<br/>PyMuPDF]
    W --> H{header row found?<br/>POS. DESCRIPTION AMOUNT UNIT}
    H -->|yes| C[assign words to columns by x<br/>group rows by y]
    C --> R{row has POS number?}
    R -->|yes| LI[LineItem position, description, quantity, unit]
    R -->|no, has text| APP[append to previous description]
    R -->|no| STOP[end of table]
    LI --> V{positions == 1..n?}
    V -->|yes| OUT[ordered LineItems]
    V -->|no| LLM
    H -->|no| LLM[Gemini structured call<br/>text layer + page images]
    LLM --> OUT
```

German number formats (`1.250,00`), wrapped descriptions and German column names are
handled in the parser. Positions are the printed POS numbers; they are the submission index.

## 4. Assessment (`assess.py`, `llm.py`)

Three parallel Gemini calls on the same prompt return, per line item, a coverage
probability and a price interval; the runs are aggregated in log space. The prompt carries
the verdicts of every reviewed game (`out/games.jsonl`) and no photo. Chosen on the
strategy benchmark in `docs/bench.md`.

```mermaid
flowchart TD
    POL[policy.txt] --> PROMPT
    DESC[description.txt] --> PROMPT
    ITEMS[LineItems] --> PROMPT
    LES[lessons: earlier items with<br/>expert value bounds or 'not paid'] --> PROMPT
    CSV[data/prices.csv<br/>raw market rows] --> PROMPT
    PROMPT[system prompt: claims expert] --> G1{{Gemini 3.7 Flash, low}}
    PROMPT --> G2{{Gemini 3.7 Flash, low}}
    PROMPT --> G3{{Gemini 3.7 Flash, low}}
    G1 --> AGG[aggregate: mean p_covered,<br/>geometric mean median,<br/>sigma = within + between runs]
    G2 --> AGG
    G3 --> AGG
    AGG --> CAPS[keyword caps p <= 0.3:<br/>ancillary fees, duplicate drying gear,<br/>preventive work, no quantity]
    CAPS --> EST[Estimate p_covered, median, sigma]
```

Why three runs: one median outlier (room drying 280 vs 600) moves 4k of income; the
ensemble halves the run-to-run spread at 3 s extra. Why lessons: +25% net on the reviewed
games, and the expert's fixed habits (ancillary fees are 0 whatever the policy says,
upgrades are paid at the standard grade) are only learnable from verdicts. Why no photo:
the photos carry no item-level evidence and lower Flash's prices. Each call is metered
(input, cached, output, thinking tokens, seconds) into `out/runs.jsonl`, together with the
raw per-run assessments.

## 5. Pricing (`pricing.py`)

Belief per item: `t = 0` with probability `1 - p_covered`, else lognormal(median, sigma).
Two independent decisions, both closed form or a 1-D grid.

```mermaid
flowchart LR
    EST[Estimate] --> CQ{p_covered >= 0.5?}
    CQ -->|no| A0[a = 0]
    CQ -->|yes| CH[charge a = argmax over grid of<br/>a times P paid given t and opponent limits]
    EST --> LQ{p_covered >= 2/3?}
    LQ -->|no| B0[b = 0]
    LQ -->|yes| LIM[limit b: largest a with<br/>P t >= a given a >= 2/3<br/>normal conjugacy in log space]
    OPP[(Opponents<br/>charge_bias, charge_sigma,<br/>limit_bias, limit_sigma)] --> CH
    OPP --> LIM
    CH --> S[Submission position, a, b]
    LIM --> S
```

Issuer: monopoly pricing against an unknown threshold; with `sigma = 0.2` the optimum is
0.78 median, with 0.05 it is 0.90 median. Insurer: reject when the probability of a fair
charge drops below 2/3 (wrongful rejection costs 0.5a extra, accepting fraud costs a), with
the opponent's own price treated as a noisy signal about `t`.

## 6. Submit and override (`api.py`, `run.py`)

```mermaid
flowchart LR
    S[Submissions] -->|PUT /api/games/id/submissions<br/>index, charge_price, acceptance_limit| API[(Game API)]
    S --> J[out/case_NN/submission.json]
    S --> L[out/runs.jsonl record:<br/>items, estimates, submission,<br/>llm_calls, seconds, opponents]
    H([Human]) -->|run.py override id pos a b| J
    J -->|resubmit all items, last write wins| API
```

Auto-submit first, then a human may correct single positions; the API keeps the last write.

## 7. Learning between games (`fit.py`)

```mermaid
flowchart TD
    LB[(Leaderboard /api/transactions<br/>issuer, reviewer, index, amount, accepted)] --> R
    LOG[(runs.jsonl: our median per item)] --> R[log residual r = ln amount - ln our median]
    R -->|opponent charges we reviewed| CB[charge_bias, charge_sigma<br/>weighted mean and std]
    R -->|our charges they reviewed, accept or reject| LBIAS[limit_bias<br/>probit max likelihood]
    CB --> OPP[(Opponents)]
    LBIAS --> OPP
    OPP -->|next game| PR[pricing.py]
    W[exponential forgetting 0.8 per game] --> R
```

Needs `C2F_TEAM` (our leaderboard name) and at least 20 observations; otherwise the
cautious default stays. `t` is never exposed, so our own median is the proxy.

## 8. Operations

```mermaid
flowchart LR
    T0[start_time] --> K[poll key, ~1 s]
    K --> D[decrypt + load, 0.2 s]
    D --> X[parse table, 0 s]
    X --> G[Gemini, 7 to 15 s]
    G --> P[price, ms]
    P --> U[PUT submission, 0.3 s]
    U --> H[human override window, rest of the minute]
    H --> T60[end of game]
```

`uv run python -m c2f.run play` loops over all 100 games (Sat 15:00 to Sun 11:50, every
12.6 minutes), catches errors per game and continues. `uv run python -m c2f.insights`
summarizes tokens and latency per model from the run log.

## Verification

- `tests/`: pricing rules, parser on synthetic and real case 0 PDFs, pipeline with mocked
  LLM, opponent fit recovering synthetic field parameters (15 tests).
- `c2f/simulate.py`: round-robin tournament (every team against every other in both roles)
  of the model against its own variants and five naive heuristics. Profitable only with
  `sigma <= 0.2` and coverage errors near 5%; hence the emphasis on the assessment step.
