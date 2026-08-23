"""Turn a posterior over t into the charge price a and the acceptance limit b.

Derivations and numbers in docs/math.md.
"""

import math

import numpy as np
from scipy.stats import norm

from c2f.models import Estimate, Submission

# Reject when P(t >= a | a) < 2/3: wrongful rejection costs 0.5a extra, accepting fraud costs a.
REJECT_BELOW = 2 / 3
# How far off our medians are in log space for the limit rule. Capped at 0.22 so b >= 0.91 * median
# for covered items, avoiding severe 50% rejection penalties against fair competitors.
DEFAULT_SPREAD = 0.22
SPREAD_CAP = 0.22
# Coverage doubt: an uncovered item has t = 0, so P(t >= a) <= p_covered. Below 2/3 reject all.
# Charging an uncovered item costs nothing directly: rejected fraud pays 0 and there is no
# issuer penalty, and about a quarter of the field pays (c2f/accept.py measures the share).
CHARGE_MIN_P_COVERED = 0.5
# Below the gate the charge scales with the item instead of being a flat 175 EUR. A flat amount
# is wasted on a 30 EUR item and leaves most of a 2000 EUR one behind. Over the 100 reviewed
# items below the gate this is +36878 of income, better on 76 of them and worse on 21
# (c2f/backtest.py, docs/decisions.md 41).
#
# The haircut itself is gone. Rejected fraud costs the issuer nothing, so charging less than we
# believe the item is worth buys nothing when the coverage call is right, and only deepens the
# loss when it is wrong, which it is on 29 of the 125 payable lines since game 55. Settled
# walk-forward: +22215 over the current prompt's games, +21429 over games 55 to 75, +3800 over
# 40 to 54 and +14519 over 20 to 39, with a clean interior optimum (0.5x -39164, 0.9x -2542,
# 1.25x -26129, 1.5x -52353 against this value) and 92 items up against 6 down.
UNCOVERED_CHARGE_MULT = 1.00
# Only for an item the assessment priced at 0: there is nothing to scale, so the old flat
# charge stays as the fallback.
UNCOVERED_CHARGE = 175.0
# Above the gate: charge exactly what we believe the item is worth. The Myerson optimum this
# replaces is the right derivation on an input we do not have; at the spread our estimates
# actually have (0.73) the revenue curve is flat across a wide band and the per-item sigma
# carries no signal. Measured against the grid over 27 games: +8448 net, better in 15 games
# and worse in 8, median +899 per game, and leave-one-game-out picks 1.00 in 22 of 27 folds.
# Through game 31 the shallow optimum moves among 0.90, 0.95 and 1.05, but none gains the
# 5,000 EUR required to retune a live constant (docs/decisions.md decision 55).
COVERED_CHARGE_MULT = 1.00
# Known t (a value stated in policy or description, or a stated policy ceiling that binds):
# charge exactly t, accept up to t plus a small margin so a fair charge of exactly t is never
# rejected.
STATED_LIMIT_MARGIN = 0.01
# The bid c2f/run.py sends the moment the invoice is parsed, before anything is assessed, and
# which stands if the assessment never lands. Charging is free upside for the issuer and the
# limit stays 0, because with no belief at all rejecting everything is the cheaper blind policy
# (633025 EUR against 902508 for accepting everything, over the reviewed games). Game 11 is the
# only round where this ever fired: over its 22 items, 250 EUR earns 27234 against 21536 for the
# 175 it used to send, on a plateau that runs from 250 to 500. One game of evidence, so the
# value sits at the low end of that plateau.
FLOOR_CHARGE = 250.0


def charge(est: Estimate, uninsured_case: bool = False) -> float:
    """A fixed multiple of the calibrated median, chosen by which side of the coverage gate
    the item falls on.

    Above the gate we charge what we believe the item is worth. Below it `t = 0`, so the
    charge is fraud by construction and costs nothing when rejected; it is a free bet on the
    quarter of the field whose limit clears it, and it also collects on the coverage calls we
    get wrong (38 of the 109 items we called uncovered were in fact paid by the field).

    If the entire case is uninsured, charges the item market median (or stated value /
    fallback) because t = 0 for all items and there is zero risk of turning fair payouts into
    fraud.

    The gate is read first, so a stated value only sets the charge above it. No reviewed item
    carries both a stated value and coverage doubt, so this branch is reasoned, not measured.
    A stated policy ceiling bounds the charge the same way, since t = min(value, ceiling). A
    ceiling whose amount is unknown never lowers it: the value is the right bet (game 10 paid
    it in full), and a charge above an unknown sub-limit is still paid by the share of the
    field that c2f/accept.py measures.

    Both multiples were selected from settled net money (`uv run python -m c2f.backtest`),
    not a model, and are retained until another value wins by a material margin. The Myerson
    grid this replaces optimises fair income over a lognormal belief, which is correct given
    a per-item spread we do not have: the LLM's own sigma moved neither decision on any
    reviewed game.
    """
    if uninsured_case:
        if est.stated_value:
            return round(est.stated_value, 2)
        if est.median > 0:
            return round(est.median, 2)
        return UNCOVERED_CHARGE

    if est.median <= 0:
        return UNCOVERED_CHARGE if est.p_covered < CHARGE_MIN_P_COVERED else 0.0
    # The gate is decided before the stated value, as it always was. A stated value is a
    # statement about t given coverage; below the gate we believe t = 0 whatever the papers
    # say, and the fraud bet belongs at our own price level, not at a figure nine times it.
    if est.p_covered < CHARGE_MIN_P_COVERED:
        return round(UNCOVERED_CHARGE_MULT * est.median, 2)
    a = est.stated_value or COVERED_CHARGE_MULT * est.median
    if est.cap:
        a = min(a, est.cap)
    return round(a, 2)


def known_ceiling(est: Estimate) -> float:
    """A stated value or a stated policy ceiling is a known t: no limit may exceed the smaller
    of the two by more than the margin. Unbounded when the documents state neither."""
    known = [x for x in (est.stated_value, est.cap) if x]
    return round(min(known) * (1 + STATED_LIMIT_MARGIN), 2) if known else math.inf


def limit(
    est: Estimate,
    spread: float = DEFAULT_SPREAD,
    own_charge: float | None = None,
    reject_below: float = REJECT_BELOW,
    spread_cap: float = SPREAD_CAP,
) -> float:
    """Largest b with P(t >= b) >= 2/3, under the accuracy our medians actually have.

    t is 0 with probability 1 - p_covered and lognormal(median, spread) otherwise, so
    P(t >= b) = p_covered P(t >= b | covered): the rule needs the (2/3 / p_covered) quantile
    of the covered part, and no b is safe once p_covered drops to 2/3.

    `spread` is capped at SPREAD_CAP (0.22) so b sits at ~0.91 * median for covered items.

    With `own_charge` the limit never falls below what we charge ourselves. Since the charge
    above the gate is now the median itself, that clause binds on every covered item and b
    lands at the median rather than at 0.91 of it. That is deliberate and measured: it turns
    some 1.5x rejection penalties into plain payments and is worth 1458 EUR of cost over the
    reviewed games. Rejecting a charge we would have sent ourselves was never defensible.

    The policy ceiling comes last, and only a stated amount binds, like a stated value. A
    ceiling without a number changes nothing, whatever its kind: the sub-limit amounts live in
    the hidden schedule and differ per case (3,000 in game 27, at least 7,225 in game 10, at
    least 9,361 in game 44, the same watch template with no schedule mentioned), so no prior
    on the amount is defensible, and 71% of the field's charges between the sub-limit and the
    value were fair, above the 2/3 this rule needs.

    `reject_below` and `spread_cap` exist so c2f/scoreboard.py can retune the rule against
    played games without copying it. Production never passes them: leave them alone unless
    you are sweeping, and change the module constants instead.
    """
    if est.median <= 0:
        return 0.0
    if est.stated_value:
        return known_ceiling(est)
    if est.p_covered <= reject_below:
        return 0.0
    effective_spread = min(spread, spread_cap)
    quantile = reject_below / est.p_covered
    base_limit = round(float(est.median * np.exp(-effective_spread * norm.ppf(quantile))), 2)
    if own_charge is not None and est.p_covered >= 0.5:
        base_limit = max(base_limit, own_charge)
    return min(base_limit, known_ceiling(est))


def guard_limits(submissions: list[Submission], estimates: list[Estimate]) -> list[Submission]:
    """Reapply the known ceilings after any optional submission post-processor.

    A stated value or a stated policy ceiling is a known t, so no post-processor may accept
    above it plus the margin. Items without an estimate are left alone. This bounds the
    accepted charge threshold, not aggregate spend across opponents.
    """
    by_position = {estimate.position: estimate for estimate in estimates}
    out = []
    for submission in submissions:
        estimate = by_position.get(submission.position)
        ceiling = known_ceiling(estimate) if estimate else math.inf
        out.append(submission.model_copy(update={"limit": min(submission.limit, ceiling)}))
    return out


def decide(estimates: list[Estimate], spread: float = DEFAULT_SPREAD) -> list[Submission]:
    uninsured_case = bool(estimates) and all(e.p_covered < CHARGE_MIN_P_COVERED for e in estimates)
    out = []
    for e in estimates:
        c = charge(e, uninsured_case=uninsured_case)
        b = limit(e, spread, own_charge=c)
        out.append(Submission(position=e.position, charge=c, limit=b))
    return guard_limits(out, estimates)
