from c2f import plugins
from c2f.models import Estimate, Submission


def inputs():
    return (
        [Submission(position=1, charge=100, limit=250)],
        [Estimate(position=1, p_covered=1, median=250, sigma=0.2, trade="trocknung")],
    )


def test_required_plugins_are_noop_without_a_signal(monkeypatch):
    monkeypatch.setattr(plugins.reviewer_feedback, "load_history", lambda: [])
    baseline, estimates = inputs()
    result, report = plugins.apply(baseline, estimates)
    assert result == baseline
    assert not report["changed"]
    assert report["enabled"] == plugins.REQUIRED


def test_adaptive_review_is_mandatory_and_final_filter_is_item_specific(monkeypatch):
    monkeypatch.setattr(
        plugins.reviewer_feedback,
        "load_history",
        lambda: [
            {
                "game_id": 1,
                "items": [
                    {
                        "trade": "trocknung",
                        "median": 250,
                        "incoming": [{"a": 260, "verdict": "fair"}],
                        "penalty_cost": 4000,
                        "wrong_accept_cost": 1000,
                    },
                    {"trade": "trocknung", "penalty_cost": 0, "wrong_accept_cost": 0},
                    {"trade": "trocknung", "penalty_cost": 0, "wrong_accept_cost": 0},
                ],
            },
            {
                "game_id": 2,
                "items": [
                    {
                        "trade": "trocknung",
                        "median": 250,
                        "incoming": [{"a": 260, "verdict": "fair"}],
                        "penalty_cost": 4000,
                        "wrong_accept_cost": 1000,
                    },
                    {"trade": "trocknung", "penalty_cost": 0, "wrong_accept_cost": 0},
                    {"trade": "trocknung", "penalty_cost": 0, "wrong_accept_cost": 0},
                ],
            },
        ],
    )
    baseline, estimates = inputs()
    result, report = plugins.apply(baseline, estimates)
    assert result[0].limit == plugins.adaptive_filter.ceiling(baseline[0], estimates[0])
    assert 250 < result[0].limit < 300
    assert report["changed"]
    assert report["changes"] == [{"position": 1, "limit_before": 250.0, "limit_after": 274.85}]
    assert report["adaptive_review"]["reason"] == "rejections_dominate"


def test_broken_controller_never_interrupts_baseline(monkeypatch):
    baseline, estimates = inputs()
    monkeypatch.setattr(
        plugins.reviewer_feedback,
        "load_history",
        lambda: (_ for _ in ()).throw(RuntimeError("broken")),
    )
    result, report = plugins.apply(baseline, estimates)
    assert result == baseline
    assert report["errors"] == {plugins.ADAPTIVE_REVIEW: "RuntimeError"}


def test_plugin_cannot_bypass_the_final_tail_guard(monkeypatch):
    baseline = [Submission(position=1, charge=100, limit=250)]
    estimates = [Estimate(position=1, p_covered=1, median=5000, sigma=0.2)]
    monkeypatch.setattr(plugins.reviewer_feedback, "load_history", lambda: [])
    monkeypatch.setattr(
        plugins.reviewer_feedback,
        "apply",
        lambda submissions, _estimates, _history: [
            submission.model_copy(update={"limit": 9000}) for submission in submissions
        ],
    )
    result, report = plugins.apply(baseline, estimates)
    assert result == baseline
    assert not report["changed"]
