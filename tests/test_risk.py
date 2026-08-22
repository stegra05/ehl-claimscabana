import math

from c2f.models import Estimate, LineItem
from c2f.risk import RiskModel


def reviewed(position, description, median, residual, kind="service"):
    t = median * math.exp(residual)
    return {
        "position": position,
        "description": description,
        "median": median,
        "stated_value": None,
        "kind": kind,
        "t_lo": t,
        "t_hi": t,
        "verdict": "fair",
    }


def test_contexts_correct_opposite_errors_without_global_smearing():
    items = []
    for position in range(1, 7):
        items.append(reviewed(position, "ordinary cleaning", 100, -0.4))
    for position in range(7, 13):
        items.append(reviewed(position, "valuable painting restoration", 800, 0.7))
    model = RiskModel.fit([{"items": items}])

    ordinary = Estimate(position=1, p_covered=1, median=100, sigma=0.1, kind="service")
    valuable = Estimate(position=2, p_covered=1, median=800, sigma=0.1, kind="service")
    ordinary_item = LineItem(position=1, description="ordinary cleaning", quantity=1, unit="h")
    valuable_item = LineItem(
        position=2, description="valuable painting restoration", quantity=1, unit="h"
    )
    low = model.adjust(ordinary, ordinary_item)
    high = model.adjust(valuable, valuable_item)

    assert low.estimate.median < ordinary.median
    assert high.estimate.median > valuable.median
    assert low.context != high.context


def test_sparse_or_missing_history_fails_closed():
    estimate = Estimate(position=1, p_covered=1, median=100, sigma=0.2)
    item = LineItem(position=1, description="unknown machine", quantity=1, unit="pcs")
    adjustment = RiskModel.fit([]).adjust(estimate, item)
    assert adjustment.estimate == estimate
    assert adjustment.ood_score == 1.0


def test_outlier_only_widens_uncertainty():
    history = [
        {
            "items": [
                reviewed(position, "ordinary cleaning", 100 + position, 0.0)
                for position in range(1, 9)
            ]
        }
    ]
    model = RiskModel.fit(history)
    estimate = Estimate(position=1, p_covered=1, median=10000, sigma=0.2)
    item = LineItem(position=1, description="ordinary cleaning", quantity=1, unit="h")
    adjustment = model.adjust(estimate, item)
    assert adjustment.ood_score > 0.8
    assert adjustment.estimate.sigma > estimate.sigma

