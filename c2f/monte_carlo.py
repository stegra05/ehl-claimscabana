"""Quasi-Monte Carlo pricing over coverage, value and opponent uncertainty.

The analytic policy in :mod:`c2f.pricing` conditions on a covered item and applies hard
coverage cutoffs. This policy samples the full posterior, including the point mass at t=0,
and directly maximizes issuer income and minimizes reviewer cost under the game payoff.

Sobol samples make the result deterministic and low variance. The default 4096 draws take
milliseconds per item, so this does not compete with the LLM for the 20 second budget.
"""

import math

import numpy as np
from scipy.stats import norm, qmc

from c2f.models import Estimate, Opponents, Submission
from c2f.pricing import (
    CHARGE_MIN_P_COVERED,
    REJECT_BELOW,
    STATED_LIMIT_MARGIN,
    UNCOVERED_CHARGE,
)

SAMPLES = 4096
CHARGE_GRID = 320
_EPS = np.finfo(float).eps
ROBUST_SAMPLES = 2048
ROBUST_GRID = 240
RISK_AVERSION = 0.2
PARAMETER_RADIUS = 0.15


def _draws(est: Estimate, opp: Opponents, samples: int, seed: int) -> tuple[np.ndarray, ...]:
    """Draw true t plus one opponent charge and limit for each scenario."""
    if samples < 256 or samples & (samples - 1):
        raise ValueError("samples must be a power of two and at least 256")
    u = qmc.Sobol(d=6, scramble=True, seed=seed).random_base2(int(math.log2(samples)))
    u = np.clip(u, _EPS, 1 - _EPS)
    covered = u[:, 0] < est.p_covered
    # A stated value is t itself when the item is covered, so only coverage stays uncertain.
    conditional_t = (
        np.full(len(u), float(est.stated_value))
        if est.stated_value
        else est.median * np.exp(est.sigma * norm.ppf(u[:, 1]))
    )
    true_t = np.where(covered, conditional_t, 0.0)

    charge_covered = np.logical_xor(covered, u[:, 2] < opp.coverage_error)
    opponent_charge = conditional_t * np.exp(opp.charge_bias + opp.charge_sigma * norm.ppf(u[:, 3]))
    opponent_charge = np.where(charge_covered, opponent_charge, 0.0)

    limit_covered = np.logical_xor(covered, u[:, 4] < opp.coverage_error)
    opponent_limit = conditional_t * np.exp(opp.limit_bias + opp.limit_sigma * norm.ppf(u[:, 5]))
    opponent_limit = np.where(limit_covered, opponent_limit, 0.0)
    return true_t, opponent_charge, opponent_limit


def _charge(est: Estimate, true_t: np.ndarray, opponent_limit: np.ndarray) -> float:
    if est.p_covered < CHARGE_MIN_P_COVERED or est.median <= 0:
        return 0.0
    if est.stated_value:
        return round(est.stated_value, 2)
    grid = est.median * np.exp(np.linspace(-1.8, 0.8, CHARGE_GRID))
    a = grid[:, None]
    fair = a <= true_t
    paid_fraud = (~fair) & (a <= opponent_limit)
    # The secret cap rarely binds (c >= 4t), matching the analytic policy's assumption.
    income = np.where(fair | paid_fraud, a, 0.0)
    return round(float(grid[np.argmax(income.mean(axis=1))]), 2)


def _limit(est: Estimate, true_t: np.ndarray, opponent_charge: np.ndarray) -> float:
    if est.median <= 0:
        return 0.0
    # Same safety rule as the analytic policy: a fair charge of exactly t is never rejected.
    # Below the cutoff the sampler decides, with the stated value as the covered-case t.
    if est.stated_value and est.p_covered >= REJECT_BELOW:
        return round(est.stated_value * (1 + STATED_LIMIT_MARGIN), 2)

    positive = opponent_charge > 0
    if not positive.any():
        return 0.0
    a, t = opponent_charge[positive], true_t[positive]
    fair = a <= t
    accept_cost = a
    reject_cost = np.where(fair, 1.5 * a, 0.0)

    order = np.argsort(a)
    a = a[order]
    delta = (accept_cost - reject_cost)[order]
    # Index 0 means b=0 and reject every positive charge. Index k accepts the k
    # smallest charges, which is exactly the decision class represented by a limit b.
    costs = np.r_[reject_cost.sum(), reject_cost.sum() + np.cumsum(delta)]
    best = int(np.argmin(costs))
    return 0.0 if best == 0 else round(float(a[best - 1]), 2)


def decide(
    estimates: list[Estimate],
    opp: Opponents | None = None,
    samples: int = SAMPLES,
    seed: int = 20260822,
) -> list[Submission]:
    """Return deterministic expected-value submissions from sampled scenarios."""
    opponents = opp or Opponents()
    out = []
    for est in estimates:
        true_t, opponent_charge, opponent_limit = _draws(
            est, opponents, samples, seed + est.position
        )
        out.append(
            Submission(
                position=est.position,
                charge=_charge(est, true_t, opponent_limit),
                limit=_limit(est, true_t, opponent_charge),
            )
        )
    return out


def _tail_mean(values: np.ndarray, upper: bool, fraction: float = 0.1) -> np.ndarray:
    count = max(1, int(values.shape[1] * fraction))
    ordered = np.sort(values, axis=1)
    return ordered[:, -count:].mean(axis=1) if upper else ordered[:, :count].mean(axis=1)


def _robust_draws(
    est: Estimate, opp: Opponents, spread: float, samples: int, seed: int
) -> tuple[np.ndarray, ...]:
    """Sample outcome noise plus uncertainty in coverage probability and median bias."""
    if samples < 256 or samples & (samples - 1):
        raise ValueError("samples must be a power of two and at least 256")
    u = qmc.Sobol(d=8, scramble=True, seed=seed).random_base2(int(math.log2(samples)))
    u = np.clip(u, _EPS, 1 - _EPS)
    p = float(np.clip(est.p_covered, _EPS, 1 - _EPS))
    logit = math.log(p / (1 - p))
    scenario_p = 1 / (1 + np.exp(-(logit + PARAMETER_RADIUS * norm.ppf(u[:, 6]))))
    covered = u[:, 0] < scenario_p
    conditional_t = (
        np.full(samples, float(est.stated_value))
        if est.stated_value
        else est.median
        * np.exp(
            max(est.sigma, min(spread, 1.0)) * norm.ppf(u[:, 1])
            + PARAMETER_RADIUS * norm.ppf(u[:, 7])
        )
    )
    true_t = np.where(covered, conditional_t, 0.0)
    charge_covered = np.logical_xor(covered, u[:, 2] < opp.coverage_error)
    opponent_charge = conditional_t * np.exp(
        opp.charge_bias + opp.charge_sigma * norm.ppf(u[:, 3])
    )
    opponent_charge = np.where(charge_covered, opponent_charge, 0.0)
    limit_covered = np.logical_xor(covered, u[:, 4] < opp.coverage_error)
    opponent_limit = conditional_t * np.exp(
        opp.limit_bias + opp.limit_sigma * norm.ppf(u[:, 5])
    )
    opponent_limit = np.where(limit_covered, opponent_limit, 0.0)
    return true_t, opponent_charge, opponent_limit


def _robust_charge(
    est: Estimate, true_t: np.ndarray, opponent_limit: np.ndarray, risk_aversion: float
) -> float:
    if est.p_covered < CHARGE_MIN_P_COVERED:
        return UNCOVERED_CHARGE
    if est.median <= 0:
        return 0.0
    if est.stated_value:
        return round(est.stated_value, 2)
    grid = est.median * np.exp(np.linspace(-2.0, 0.5, ROBUST_GRID))
    charge = grid[:, None]
    income = np.where((charge <= true_t) | (charge <= opponent_limit), charge, 0.0)
    mean = income.mean(axis=1)
    score = (1 - risk_aversion) * mean + risk_aversion * _tail_mean(income, upper=False)
    return round(float(grid[np.argmax(score)]), 2)


def _robust_limit(
    est: Estimate, true_t: np.ndarray, opponent_charge: np.ndarray, risk_aversion: float
) -> float:
    if est.median <= 0 or est.p_covered <= REJECT_BELOW:
        return 0.0
    if est.stated_value:
        return round(est.stated_value * (1 + STATED_LIMIT_MARGIN), 2)
    positive = opponent_charge[opponent_charge > 0]
    if not len(positive):
        return 0.0
    grid = np.unique(np.r_[0.0, np.quantile(positive, np.linspace(0.0, 1.0, ROBUST_GRID))])
    charge = opponent_charge[None, :]
    fair = charge <= true_t[None, :]
    accepted = charge <= grid[:, None]
    costs = np.where(accepted, charge, np.where(fair, 1.5 * charge, 0.0))
    mean = costs.mean(axis=1)
    score = (1 - risk_aversion) * mean + risk_aversion * _tail_mean(costs, upper=True)
    return round(float(grid[np.argmin(score)]), 2)


def decide_robust(
    estimates: list[Estimate],
    opp: Opponents | None = None,
    spread: float = 0.5,
    samples: int = ROBUST_SAMPLES,
    seed: int = 20260822,
    risk_aversion: float = RISK_AVERSION,
) -> list[Submission]:
    """CVaR-aware deterministic decisions under posterior and parameter uncertainty.

    This is research-only until the promotion gate in :mod:`c2f.policy_lab` passes.
    """
    if not 0 <= risk_aversion <= 1:
        raise ValueError("risk_aversion must be between zero and one")
    opponents = opp or Opponents()
    out = []
    for est in estimates:
        true_t, opponent_charge, opponent_limit = _robust_draws(
            est, opponents, spread, samples, seed + est.position
        )
        out.append(
            Submission(
                position=est.position,
                charge=_robust_charge(est, true_t, opponent_limit, risk_aversion),
                limit=_robust_limit(est, true_t, opponent_charge, risk_aversion),
            )
        )
    return out
