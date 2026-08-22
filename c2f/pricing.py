"""Turn a posterior over t into the charge price a and the acceptance limit b.

Derivations and numbers in docs/math.md.
"""

from dataclasses import dataclass

import numpy as np
from scipy.stats import norm

from c2f.models import Estimate, Submission

# Reject when P(t >= a | a) < 2/3: wrongful rejection costs 0.5a extra, accepting fraud costs a.
REJECT_BELOW = 2 / 3
# How far off our medians are in log space for the limit rule. Capped at 0.22 so b >= 0.91 * median
# for covered items, avoiding severe 50% rejection penalties against fair competitors.
DEFAULT_SPREAD = 0.22
SPREAD_CAP = 0.22


@dataclass(frozen=True)
class ChargePolicy:
    """Configurable issuer policy selected and validated by the settlement backtest."""

    coverage_gate: float = 0.5
    uncovered_multiplier: float = 0.75
    covered_multiplier: float = 1.0

    def __post_init__(self) -> None:
        if not 0 <= self.coverage_gate <= 1:
            raise ValueError("coverage_gate must be between 0 and 1")
        if self.uncovered_multiplier < 0 or self.covered_multiplier < 0:
            raise ValueError("charge multipliers cannot be negative")


DEFAULT_CHARGE_POLICY = ChargePolicy()
# Compatibility aliases. New code should inject a ChargePolicy instead of monkeypatching them.
CHARGE_MIN_P_COVERED = DEFAULT_CHARGE_POLICY.coverage_gate
UNCOVERED_CHARGE_MULT = DEFAULT_CHARGE_POLICY.uncovered_multiplier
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
COVERED_CHARGE_MULT = DEFAULT_CHARGE_POLICY.covered_multiplier
# Known t (value stated in policy or description): charge exactly t, accept up to t plus a
# small margin so a fair charge of exactly t is never rejected.
STATED_LIMIT_MARGIN = 0.01
# Model error dominates the far tail. A non-stated reviewer limit may not automatically accept
# one incoming charge above this threshold. It is not a spend cap: several opponents can each
# charge less than this. Retrospective replay through game 31 removes the game-27 tail loss.
# Exact document values are exempt because their threshold is known rather than estimated.
MAX_UNSTATED_LIMIT = 3000.0
# Valuables need a wide limit because their descriptions often under-specify the tier. The
# portfolio tail guard still bounds the maximum exposure from that wide estimate.
VALUABLES_TRADE = "wertsachen_kunst"
VALUABLES_LIMIT_MULT = 4.0
# The bid c2f/run.py sends the moment the invoice is parsed, before anything is assessed, and
# which stands if the assessment never lands. Charging is free upside for the issuer and the
# limit stays 0, because with no belief at all rejecting everything is the cheaper blind policy
# (633025 EUR against 902508 for accepting everything, over the reviewed games). Game 11 is the
# only round where this ever fired: over its 22 items, 250 EUR earns 27234 against 21536 for the
# 175 it used to send, on a plateau that runs from 250 to 500. One game of evidence, so the
# value sits at the low end of that plateau.
FLOOR_CHARGE = 250.0


def charge(
    est: Estimate,
    uninsured_case: bool = False,
    policy: ChargePolicy | None = None,
) -> float:
    """A fixed multiple of the calibrated median, chosen by which side of the coverage gate
    the item falls on.

    Above the gate we charge what we believe the item is worth. Below it `t = 0`, so the
    charge is fraud by construction and costs nothing when rejected; it is a free bet on the
    fifth of the field whose limit clears it, and it also collects on the coverage calls we
    get wrong (38 of the 109 items we called uncovered were in fact paid by the field).

    If the entire case is uninsured, charges the item market median (or stated value /
    fallback) because t = 0 for all items and there is zero risk of turning fair payouts into
    fraud.

    The gate is read first, so a stated value only sets the charge above it. No reviewed item
    carries both a stated value and coverage doubt, so this branch is reasoned, not measured.

    Both multiples were selected from settled net money (`uv run python -m c2f.backtest`),
    not a model, and are retained until another value wins by a material margin. The Myerson
    grid this replaces optimises fair income over a lognormal belief, which is correct given
    a per-item spread we do not have: the LLM's own sigma moved neither decision on any
    reviewed game.
    """
    policy = policy or ChargePolicy(
        coverage_gate=CHARGE_MIN_P_COVERED,
        uncovered_multiplier=UNCOVERED_CHARGE_MULT,
        covered_multiplier=COVERED_CHARGE_MULT,
    )
    if uninsured_case:
        if est.stated_value:
            return round(est.stated_value, 2)
        if est.median > 0:
            return round(est.median, 2)
        return UNCOVERED_CHARGE

    if est.median <= 0:
        return UNCOVERED_CHARGE if est.p_covered < policy.coverage_gate else 0.0
    # The gate is decided before the stated value, as it always was. A stated value is a
    # statement about t given coverage; below the gate we believe t = 0 whatever the papers
    # say, and the fraud bet belongs at our own price level, not at a figure nine times it.
    if est.p_covered < policy.coverage_gate:
        return round(policy.uncovered_multiplier * est.median, 2)
    if est.stated_value:
        return round(est.stated_value, 2)
    return round(policy.covered_multiplier * est.median, 2)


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

    `reject_below` and `spread_cap` exist so c2f/scoreboard.py can retune the rule against
    played games without copying it. Production never passes them: leave them alone unless
    you are sweeping, and change the module constants instead.
    """
    if est.median <= 0:
        return 0.0
    if est.stated_value:
        return round(est.stated_value * (1 + STATED_LIMIT_MARGIN), 2)
    if est.p_covered <= reject_below:
        return 0.0
    if est.trade == VALUABLES_TRADE:
        base_limit = round(est.median * VALUABLES_LIMIT_MULT, 2)
    else:
        effective_spread = min(spread, spread_cap)
        quantile = reject_below / est.p_covered
        base_limit = round(float(est.median * np.exp(-effective_spread * norm.ppf(quantile))), 2)
    if own_charge is not None and est.p_covered >= 0.5:
        base_limit = max(base_limit, own_charge)
    return min(base_limit, MAX_UNSTATED_LIMIT)


def guard_limits(submissions: list[Submission], estimates: list[Estimate]) -> list[Submission]:
    """Reapply the tail invariant after any optional submission post-processor.

    Missing estimates are treated as unstated. An explicit positive document value is exempt
    from the flat cap but remains bounded to that known value plus its margin. This bounds the
    accepted charge threshold, not aggregate spend across opponents.
    """
    by_position = {estimate.position: estimate for estimate in estimates}
    out = []
    for submission in submissions:
        estimate = by_position.get(submission.position)
        ceiling = (
            round(estimate.stated_value * (1 + STATED_LIMIT_MARGIN), 2)
            if estimate and estimate.stated_value
            else MAX_UNSTATED_LIMIT
        )
        out.append(submission.model_copy(update={"limit": min(submission.limit, ceiling)}))
    return out


def decide(
    estimates: list[Estimate],
    spread: float = DEFAULT_SPREAD,
    charge_policy: ChargePolicy | None = None,
) -> list[Submission]:
    policy = charge_policy or ChargePolicy(
        coverage_gate=CHARGE_MIN_P_COVERED,
        uncovered_multiplier=UNCOVERED_CHARGE_MULT,
        covered_multiplier=COVERED_CHARGE_MULT,
    )
    uninsured_case = bool(estimates) and all(e.p_covered < policy.coverage_gate for e in estimates)
    out = []
    for e in estimates:
        c = charge(e, uninsured_case=uninsured_case, policy=policy)
        b = limit(e, spread, own_charge=c)
        out.append(Submission(position=e.position, charge=c, limit=b))
    return guard_limits(out, estimates)
