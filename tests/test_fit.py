import numpy as np

from c2f import fit
from c2f.models import Opponents


def test_fit_recovers_field_parameters(monkeypatch):
    monkeypatch.setattr(fit.calibrate, "calibration", lambda: fit.calibrate.Calibration())
    rng = np.random.default_rng(1)
    true = Opponents(charge_bias=0.15, charge_sigma=0.25, limit_bias=0.3, limit_sigma=0.25)
    games = list(range(1, 6))
    medians = {g: {p: (100.0 * (p + 1), "service") for p in range(1, 9)} for g in games}
    monkeypatch.setattr(fit, "our_estimates", lambda: medians)

    def fake_tx(game_id, team):
        rows = []
        for p, (m, _kind) in medians[game_id].items():
            for opp in range(8):
                a = m * np.exp(rng.normal(true.charge_bias, true.charge_sigma))
                rows.append(
                    {
                        "issuer": f"o{opp}",
                        "reviewer": team,
                        "line_item_index": p,
                        "amount": a,
                        "accepted": True,
                    }
                )
                ours = m * np.exp(rng.normal(-0.2, 0.2))
                b = m * np.exp(rng.normal(true.limit_bias, true.limit_sigma))
                rows.append(
                    {
                        "issuer": team,
                        "reviewer": f"o{opp}",
                        "line_item_index": p,
                        "amount": ours,
                        "accepted": ours <= b,
                    }
                )
        return rows

    monkeypatch.setattr(fit.api, "transactions", fake_tx)
    got = fit.fit("us", games)
    assert abs(got.charge_bias - true.charge_bias) < 0.05
    assert abs(got.charge_sigma - true.charge_sigma) < 0.05
    assert abs(got.limit_bias - true.limit_bias) < 0.1


def test_fit_returns_default_without_data(monkeypatch):
    monkeypatch.setattr(fit, "our_estimates", lambda: {})
    assert fit.fit("us", [1, 2]) == Opponents()


def test_fit_applies_the_calibration_for_each_item_kind(monkeypatch):
    monkeypatch.setattr(
        fit,
        "our_estimates",
        lambda: {1: {1: (100.0, "service"), 2: (100.0, "goods")}},
    )
    monkeypatch.setattr(
        fit.calibrate,
        "calibration",
        lambda: fit.calibrate.Calibration({"service": 0.5, "goods": -0.2}),
    )
    monkeypatch.setattr(
        fit.api,
        "transactions",
        lambda game, team: [
            {
                "issuer": "other",
                "reviewer": team,
                "line_item_index": 1,
                "amount": 100 * np.exp(0.5),
                "accepted": True,
            },
            {
                "issuer": "other",
                "reviewer": team,
                "line_item_index": 2,
                "amount": 100 * np.exp(-0.2),
                "accepted": True,
            },
        ],
    )
    got = fit.evidence("us", [1])[0]
    assert np.allclose(got.charge_residuals, [0.0, 0.0])
