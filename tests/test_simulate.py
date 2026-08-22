import numpy as np

from c2f.simulate import COVERED_PRIOR, FIELD, run


def test_a_team_result_does_not_depend_on_its_position_in_the_field():
    """Shared RNG would make a slot worth several points and confound every A/B."""
    forward = run(FIELD, rounds=20, seed=0)
    reversed_ = run(list(reversed(FIELD)), rounds=20, seed=0)
    # Only the order of the float accumulation differs, never the draws a team sees.
    assert forward.keys() == reversed_.keys()
    assert all(np.isclose(forward[k], reversed_[k]) for k in forward)


def test_coverage_beliefs_are_calibrated():
    team = next(tm for tm in FIELD if tm.name == "model s=0.20")
    truth = np.random.default_rng([0, 0])
    rng = np.random.default_rng([0, 1])
    beliefs, actual = [], []
    for _ in range(400):
        t = np.exp(truth.normal(np.log(300), 0.8, 8))
        covered = truth.random(8) < COVERED_PRIOR
        beliefs += [e.p_covered for e in team.beliefs(np.where(covered, t, 0.0), covered, rng)]
        actual += list(covered)
    beliefs, actual = np.array(beliefs), np.array(actual)
    # Stated probability matches the realised frequency, and wrong calls stay near the rate.
    assert abs(beliefs.mean() - actual.mean()) < 0.03
    assert abs(((beliefs >= 0.5) != actual).mean() - team.coverage_error) < 0.03
