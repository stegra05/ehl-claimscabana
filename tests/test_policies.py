import math

from scipy.stats import lognorm

from c2f.models import Estimate, Opponents
from c2f.policies import AdaptiveFairPolicy
from c2f.pricing import decide
from c2f.run import pricing_decisions

OPPONENTS = Opponents()
POLICY = AdaptiveFairPolicy()


def est(p_covered: float = 1.0, sigma: float = 0.2) -> Estimate:
    return Estimate(position=1, p_covered=p_covered, median=100.0, sigma=sigma)


def test_charge_respects_total_fraud_risk_after_cent_rounding():
    e = est()
    a = POLICY.charge(e, OPPONENTS)
    fraud_probability = lognorm(s=e.sigma, scale=e.median).cdf(a)
    assert fraud_probability <= POLICY.max_charge_fraud_risk


def test_coverage_uncertainty_can_make_positive_charge_infeasible():
    assert POLICY.charge(est(p_covered=0.98), OPPONENTS) == 0.0


def test_limit_bounds_probability_of_rejecting_a_fair_charge():
    e = est()
    b = POLICY.limit(e, OPPONENTS)
    probability_t_above_limit = e.p_covered * lognorm(s=e.sigma, scale=e.median).sf(b)
    assert probability_t_above_limit <= POLICY.max_fair_rejection_risk


def test_uncertainty_moves_both_decisions_toward_fairness():
    tight, wide = est(sigma=0.05), est(sigma=0.3)
    assert POLICY.charge(wide, OPPONENTS) < POLICY.charge(tight, OPPONENTS)
    assert POLICY.limit(wide, OPPONENTS) > POLICY.limit(tight, OPPONENTS)


def test_stated_value_uses_exact_charge_and_point_one_percent_limit_margin():
    e = Estimate(
        position=1,
        p_covered=1.0,
        median=420.0,
        sigma=0.2,
        stated_value=420.0,
    )
    assert POLICY.charge(e, OPPONENTS) == 420.0
    assert POLICY.limit(e, OPPONENTS) == 420.42


def test_uncovered_item_is_zero_on_both_sides():
    e = est(p_covered=0.0)
    assert POLICY.charge(e, OPPONENTS) == 0.0
    assert POLICY.limit(e, OPPONENTS) == 0.0


def test_invalid_risk_budget_is_rejected():
    for value in (0.0, 1.0, -0.1):
        try:
            AdaptiveFairPolicy(max_charge_fraud_risk=value)
        except ValueError:
            pass
        else:
            raise AssertionError(f"accepted invalid risk budget {value}")


def test_decide_preserves_positions():
    estimates = [
        est(),
        est().model_copy(update={"position": 7, "median": 200.0}),
    ]
    submissions = POLICY.decide(estimates, OPPONENTS)
    assert [submission.position for submission in submissions] == [1, 7]
    assert all(math.isfinite(submission.charge) for submission in submissions)


def test_shadow_mode_keeps_current_policy_as_live_decision():
    estimates = [est()]
    live, shadow = pricing_decisions(estimates, OPPONENTS)
    assert live == decide(estimates, OPPONENTS)
    assert shadow == POLICY.decide(estimates, OPPONENTS)
    assert live != shadow
