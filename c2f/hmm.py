"""Two-state Gaussian HMM for forecasting opponent market regimes.

Each observation is one game's fitted field model. Hidden states capture persistent market
regimes such as conservative and aggressive play. The forecast mixes the state-conditional
opponent models using the next-game state probability.

A two-state fit on six observations is easy to over-read: one anomalous game becomes its own
state whose transition row is still the symmetric prior, and the forecast then lands halfway
between normal and anomalous. `forecast` returns None unless both states carry real posterior
mass, so the caller keeps the pooled fit instead.
"""

from dataclasses import dataclass

import numpy as np
from scipy.special import logsumexp

from c2f.models import Opponents

STATES = 2
MIN_GAMES = 6
ITERATIONS = 40
# Expected games per state below which the regime is a single outlier, not a regime.
MIN_OCCUPANCY = 2.0


@dataclass
class HiddenStates:
    probabilities: np.ndarray
    transition: np.ndarray


def _emissions(x: np.ndarray, means: np.ndarray, variances: np.ndarray) -> np.ndarray:
    return -0.5 * (
        np.log(2 * np.pi * variances)[None, :, :]
        + (x[:, None, :] - means[None, :, :]) ** 2 / variances[None, :, :]
    ).sum(axis=2)


def _forward_backward(
    log_emit: np.ndarray, transition: np.ndarray, start: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    n = len(log_emit)
    log_trans = np.log(transition)
    alpha = np.empty((n, STATES))
    alpha[0] = np.log(start) + log_emit[0]
    for t in range(1, n):
        alpha[t] = log_emit[t] + logsumexp(alpha[t - 1, :, None] + log_trans, axis=0)
    beta = np.zeros((n, STATES))
    for t in range(n - 2, -1, -1):
        beta[t] = logsumexp(log_trans + log_emit[t + 1] + beta[t + 1], axis=1)
    log_gamma = alpha + beta
    gamma = np.exp(log_gamma - logsumexp(log_gamma, axis=1, keepdims=True))
    xi = np.empty((n - 1, STATES, STATES))
    for t in range(n - 1):
        z = alpha[t, :, None] + log_trans + log_emit[t + 1, None, :] + beta[t + 1, None, :]
        xi[t] = np.exp(z - logsumexp(z))
    return gamma, xi


def infer(features: np.ndarray, iterations: int = ITERATIONS) -> HiddenStates:
    """Fit a two-state diagonal Gaussian HMM with Baum-Welch."""
    x = np.asarray(features, dtype=float)
    if x.ndim != 2 or len(x) < MIN_GAMES:
        raise ValueError(f"need at least {MIN_GAMES} game observations")
    centred = x - x.mean(axis=0)
    _, _, vh = np.linalg.svd(centred, full_matrices=False)
    projection = centred @ vh[0]
    means = np.stack([x[np.argmin(projection)], x[np.argmax(projection)]])
    global_var = np.maximum(x.var(axis=0), 0.01**2)
    variances = np.stack([global_var, global_var])
    transition = np.array([[0.85, 0.15], [0.15, 0.85]])
    start = np.array([0.5, 0.5])
    floor = np.maximum(global_var * 0.05, 0.01**2)

    for _ in range(iterations):
        gamma, xi = _forward_backward(_emissions(x, means, variances), transition, start)
        weight = np.maximum(gamma.sum(axis=0), 1e-9)
        means = (gamma.T @ x) / weight[:, None]
        variances = np.maximum(
            (gamma[:, :, None] * (x[:, None, :] - means[None, :, :]) ** 2).sum(axis=0)
            / weight[:, None],
            floor,
        )
        # A small symmetric prior prevents a short sequence from creating absorbing states.
        counts = xi.sum(axis=0) + 0.5
        transition = counts / counts.sum(axis=1, keepdims=True)
        start = (gamma[0] + 0.5) / (gamma[0].sum() + STATES * 0.5)
    gamma, _ = _forward_backward(_emissions(x, means, variances), transition, start)
    return HiddenStates(probabilities=gamma, transition=transition)


def _state_model(models: list[Opponents], weights: np.ndarray) -> Opponents:
    w = weights / weights.sum()

    def moment(mean_name: str, sigma_name: str) -> tuple[float, float]:
        values = np.array([getattr(m, mean_name) for m in models])
        sigmas = np.array([getattr(m, sigma_name) for m in models])
        mean = float(w @ values)
        variance = float(w @ (sigmas**2 + (values - mean) ** 2))
        return mean, min(max(variance**0.5, 0.1), 1.0)

    charge_bias, charge_sigma = moment("charge_bias", "charge_sigma")
    limit_bias, limit_sigma = moment("limit_bias", "limit_sigma")
    return Opponents(
        charge_bias=charge_bias,
        charge_sigma=charge_sigma,
        limit_bias=limit_bias,
        limit_sigma=limit_sigma,
        coverage_error=float(w @ np.array([m.coverage_error for m in models])),
    )


def forecast(models: list[Opponents]) -> Opponents | None:
    """Forecast the next game's field model, or None if no two regimes are supported."""
    features = np.array([[m.charge_bias, m.limit_bias] for m in models])
    hidden = infer(features)
    if hidden.probabilities.sum(axis=0).min() < MIN_OCCUPANCY:
        return None
    state_models = [_state_model(models, hidden.probabilities[:, state]) for state in range(STATES)]
    next_state = hidden.probabilities[-1] @ hidden.transition

    def mix(mean_name: str, sigma_name: str) -> tuple[float, float]:
        values = np.array([getattr(m, mean_name) for m in state_models])
        sigmas = np.array([getattr(m, sigma_name) for m in state_models])
        mean = float(next_state @ values)
        variance = float(next_state @ (sigmas**2 + (values - mean) ** 2))
        return mean, min(max(variance**0.5, 0.1), 1.0)

    charge_bias, charge_sigma = mix("charge_bias", "charge_sigma")
    limit_bias, limit_sigma = mix("limit_bias", "limit_sigma")
    return Opponents(
        charge_bias=charge_bias,
        charge_sigma=charge_sigma,
        limit_bias=limit_bias,
        limit_sigma=limit_sigma,
        coverage_error=float(next_state @ np.array([m.coverage_error for m in state_models])),
    )
