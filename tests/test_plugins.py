from c2f import plugins
from c2f.models import Estimate, Submission


def inputs():
    return (
        [Submission(position=1, charge=100, limit=250)],
        [Estimate(position=1, p_covered=1, median=100, sigma=0.2, trade="trocknung")],
    )


def test_plugins_are_noop_by_default(monkeypatch):
    monkeypatch.delenv(plugins.ENV, raising=False)
    baseline, estimates = inputs()
    result, report = plugins.apply(baseline, estimates)
    assert result == baseline
    assert not report["changed"]


def test_adaptive_review_is_one_flag_and_keeps_gate(monkeypatch):
    monkeypatch.setenv(plugins.ENV, plugins.ADAPTIVE_REVIEW)
    monkeypatch.setattr(
        plugins.reviewer_feedback,
        "load_history",
        lambda: [
            {
                "game_id": 1,
                "items": [
                    {"trade": "trocknung", "penalty_cost": 4000, "wrong_accept_cost": 1000},
                    {"trade": "trocknung", "penalty_cost": 0, "wrong_accept_cost": 0},
                    {"trade": "trocknung", "penalty_cost": 0, "wrong_accept_cost": 0},
                ],
            },
            {
                "game_id": 2,
                "items": [
                    {"trade": "trocknung", "penalty_cost": 4000, "wrong_accept_cost": 1000},
                    {"trade": "trocknung", "penalty_cost": 0, "wrong_accept_cost": 0},
                    {"trade": "trocknung", "penalty_cost": 0, "wrong_accept_cost": 0},
                ],
            },
        ],
    )
    baseline, estimates = inputs()
    result, report = plugins.apply(baseline, estimates)
    assert result[0].limit == 500
    assert report["changed"]
    assert report["changes"] == [{"position": 1, "limit_before": 250.0, "limit_after": 500.0}]
    assert report["adaptive_review"]["reason"] == "rejections_dominate"


def test_unknown_or_broken_plugin_never_interrupts_baseline(monkeypatch):
    baseline, estimates = inputs()
    monkeypatch.setenv(plugins.ENV, "typo")
    assert plugins.apply(baseline, estimates)[0] == baseline

    monkeypatch.setenv(plugins.ENV, plugins.ADAPTIVE_REVIEW)
    monkeypatch.setattr(
        plugins.reviewer_feedback,
        "load_history",
        lambda: (_ for _ in ()).throw(RuntimeError("broken")),
    )
    result, report = plugins.apply(baseline, estimates)
    assert result == baseline
    assert report["error"] == "RuntimeError"


def test_fraud_shock_brake_is_independently_opt_in(monkeypatch):
    monkeypatch.setenv(plugins.ENV, plugins.FRAUD_SHOCK)
    monkeypatch.setattr(
        plugins.reviewer_feedback,
        "load_history",
        lambda: [
            {
                "game_id": 27,
                "items": [{"penalty_cost": 0, "wrong_accept_cost": 48274.57}],
            }
        ],
    )
    baseline = [Submission(position=1, charge=12000, limit=12120)]
    estimates = [Estimate(position=1, p_covered=1, median=12000, sigma=0.2)]

    result, report = plugins.apply(baseline, estimates)

    assert result == [Submission(position=1, charge=12000, limit=3000)]
    assert report["changed"]
    assert report["changes"] == [{"position": 1, "limit_before": 12120.0, "limit_after": 3000.0}]
    assert report["fraud_shock"]["active"]


def test_broken_fraud_shock_brake_fails_closed(monkeypatch):
    monkeypatch.setenv(plugins.ENV, plugins.FRAUD_SHOCK)
    monkeypatch.setattr(plugins.reviewer_feedback, "load_history", lambda: [{}])
    monkeypatch.setattr(
        plugins.fraud_shock,
        "apply",
        lambda *_: (_ for _ in ()).throw(RuntimeError("broken")),
    )
    baseline, estimates = inputs()

    result, report = plugins.apply(baseline, estimates)

    assert result == baseline
    assert report["error"] == "RuntimeError"
