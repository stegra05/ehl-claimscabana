import numpy as np

from c2f.hmm import forecast, infer
from c2f.models import Opponents


def test_hmm_learns_persistent_states_and_follows_the_latest_regime():
    cautious = [
        Opponents(charge_bias=-0.3, charge_sigma=0.15, limit_bias=-0.4, limit_sigma=0.2)
        for _ in range(6)
    ]
    aggressive = [
        Opponents(charge_bias=0.25, charge_sigma=0.2, limit_bias=0.35, limit_sigma=0.25)
        for _ in range(6)
    ]
    predicted = forecast(cautious + aggressive)
    pooled_bias = np.mean([m.charge_bias for m in cautious + aggressive])
    assert predicted.charge_bias > pooled_bias + 0.1
    assert predicted.limit_bias > 0.15

    states = infer(np.array([[m.charge_bias, m.limit_bias] for m in cautious + aggressive]))
    assert np.trace(states.transition) > 1.5


def test_hmm_requires_enough_games():
    with np.testing.assert_raises(ValueError):
        infer(np.zeros((5, 2)))


def test_hmm_declines_when_one_game_is_the_only_evidence_for_a_state():
    """A single outlier game must not become a regime the forecast averages towards."""
    normal = [Opponents(charge_bias=0.1, limit_bias=0.2) for _ in range(7)]
    outlier = [Opponents(charge_bias=5.0, limit_bias=5.0)]
    assert forecast(normal + outlier) is None
