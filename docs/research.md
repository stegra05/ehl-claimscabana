# Research: references and what we reuse

Strategy math lives in `docs/math.md`. This file records what exists elsewhere and what we
take from it. Researched 2026-08-22 morning, before the API handbook was available.

## Prior runs of the challenge

None found. No GitHub repo, Devpost entry or write-up mentions QuantCo "Claim to Fame" or
`c2f.public.quantco.cloud`. Treat the game as new; no strategy to copy.

## Leaderboard API (no auth, JSON, base `https://c2f.public.quantco.cloud/leaderboard/api/`)

Verified with curl:

- `games?page_size=1000`: 100 games, `id`, `start_time`, `status`. First
  `2026-08-22T13:00Z` (15:00 local), last `2026-08-23T09:50Z`, spacing 12.6 minutes.
  Use it to arm the pipeline before each release instead of polling blindly.
- `transactions?game_id=X&team=T[&line_item=i]`: rows `issuer, reviewer, line_item_index,
  amount, accepted`. Every opponent's charge `a` per item, plus whether it was accepted,
  which bounds the reviewer's `b`. `team` is required. `t` is never exposed.
- `performance?team=T`: `income, costs, issued_count, issued_accepted, reviewed_count,
  reviewed_accepted, reviewed_accepted_right, reviewed_accepted_wrong,
  reviewed_correct_rejections, reviewed_penalties`. Aggregates, but they reveal how often
  our `a` crossed `t` and how often we wrongly rejected: exactly the two calibration
  targets in `docs/math.md` section 5.
- `matchup?team=T`, `matrix`, `standings`: per-game net by opponent.

Reading the public leaderboard is allowed (it is the official status page); probing for
keys or thresholds is not. Stick to these endpoints.

## Opponent modelling input

Items are identified by `line_item_index` in document order. Extraction must keep the
invoice order exactly; a shifted index misprices every item after it.

From transactions we get per opponent and item `a_j` and `accepted`. Without `t`, fit the
charge model (`cb`, `cs` in `models.Opponents`) against our own median estimate as proxy for
`t`; bias in our estimate then cancels in the comparison of `b` to incoming `a`. Exploit an
opponent only when its acceptances of our charges above our own median are frequent.

## How insurers judge invoice prices (domain)

- Industry pattern (KI-Syndikat use case, DAT SilverDAT, Audatex Qapter, Eucon,
  ControlExpert): split invoice into labour, parts, paint, services; compare each line to a
  regional benchmark; flag at 15 to 20% deviation. That band is a reasonable prior for `s`.
  https://www.ki-syndikat.de/usecases/versicherung/27-reparaturpreisinflations-erkennung/
- Typical Kfz cuts: hourly rate above regional DEKRA average, Verbringungskosten, UPE
  surcharges above 10 to 15%, Beilackierung, Kleinteile flat fee above 2% of parts,
  Desinfektion, Probefahrt. https://kfz-unfallgutachter.berlin/ratgeber/pruefbericht-kuerzungen-control-expert/
- DEKRA hourly rates 2026, national average net: Karosserie 174, Lack 193, Mechanik 141
  EUR/h; München up to 236 / 243. Per postcode: https://www.dekra.de/de/stundenverrechnungssaetze/
- Property: Hausrat pays Neuwert, Gebäude gleitender Neuwert. Not covered: Verschleiß,
  Vorschäden, Schönheitsreparaturen beyond the damaged area, Modernisierung, Sowieso-Kosten,
  elementary damage without Elementar-Baustein, simple theft. Deductible per policy.
- Reasonableness = ortsüblich (§ 632 BGB), quantities vs Aufmaß, drying days vs protocol,
  emergency surcharges only if the emergency is plausible.

## Price references (feed `data/prices.csv`, gross incl. 19% VAT)

- Craftsman hourly rates and unit prices: clean-invoice Kostentabelle
  https://www.clean-invoice.com/wissen/allgemein/handwerker-kosten-tabelle, MyHammer
  Preisradar (per trade pages), baupreislexikon.de (per position, browse only),
  SIRADOS Lohnbarometer (free PDF) https://www.sirados.de/downloads
- Water damage: dryer rental 20 to 95 EUR/day, leak detection 150 to 450 flat.
  https://www.bautrockner-experten.de/ratgeber/wasserschaden/wasserschaden-trocknungsgraet-kosten
- Locksmith: 70 to 150 EUR daytime, above 300 is the Verbraucherzentrale's "Wucher" line.
- Regional multiplier 0.85 rural to 1.25 München; weekend +25 to 50%.
- `data/prices.csv` holds 45 starter rows (low, median, high, gross). Edit during the event
  as realized accept/reject data comes in. Caveat: Kfz part prices are model-specific.

## LLM estimation and calibration

- LLMs estimate prices reasonably (PyMC Labs benchmark: o3 13.5% MAPE, Claude 3.5 Sonnet
  20.7%) but with model-specific directional bias. https://www.pymc-labs.com/blog-posts/can-llms-play
- LLM intervals are overconfident: nominal 99% intervals cover about 65% (FermiEval,
  https://arxiv.org/abs/2510.26995). Conformal rescaling in log space fixes it; that is the
  `s` inflation step in `docs/math.md` section 5.
- Anchoring: numbers in the prompt pull the estimate; CoT does not fix it.
  https://arxiv.org/pdf/2412.06593. So: combine price-table and LLM estimate outside the
  prompt (precision-weighted in log space), or give the table as raw rows, not as "the
  reference price".
- Ask for median plus 10/90 quantiles per item, temperature 0 for extraction, a few
  samples at temperature > 0 for the estimate if latency allows.

## Invoice extraction

- Native image input beats PDF-to-text on scans; on clean digital PDFs both work, text is
  faster. https://arxiv.org/html/2509.04469v1. Plan: pypdf text first, page PNGs as fallback
  or in addition if the text layer is empty.
- One structured-output call: `position, description, quantity, unit, category
  (labour/material/flat/other)`. Compute totals in code. Pitfalls: German numbers
  (1.234,56), "2 x 3 m" quantities, pauschal items with quantity 1, rows wrapping over two
  lines, headers and subtotals that are not items.
  https://developers.openai.com/cookbook/examples/data_extraction_transformation

## Theory pointers (for the write-up)

- Issuer rule = monopoly pricing against unknown willingness to pay, Myerson virtual value
  `a - S(a)/f(a) = 0`; unique under increasing hazard rate (lognormal qualifies).
  Hartline, Mechanism Design and Approximation, ch. 3.
- Insurer rule = newsvendor critical fractile with costs 0.5a vs a, hence the 1/3 quantile,
  applied to the posterior given the opponent's price (normal-normal conjugacy in log space).
- Opponent model = fictitious play with exponential forgetting (Smyrnakis and Leslie,
  https://arxiv.org/abs/1112.2315). Winners of comparable games (IMC Prosperity, Jane Street
  ETC) credit calibrated fair values and conservative margins over clever exploitation.
