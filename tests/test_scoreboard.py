"""The digest's cost model has to agree with c2f/review.py and with c2f/pricing.py, because
its whole output is the gap between those numbers. A copy that drifts reports tuning gains
that are really model error."""

import json
from pathlib import Path

from c2f import paths, pricing
from c2f.models import Estimate
from c2f.scoreboard import _cost, _limit, _reviewed


def test_cost_charges_a_when_accepted_and_1_5a_when_a_fair_charge_is_rejected():
    """review.py books 0.5a of excess per wrongly rejected fair charge, so the total on such
    a charge is 1.5a. Rejected fraud is free."""
    inc = [(100.0, True), (200.0, True), (300.0, False)]
    assert _cost(1000.0, inc) == 600.0  # b above every charge: pay all three at face value
    assert _cost(150.0, inc) == 100.0 + 1.5 * 200.0 + 1.5 * 300.0 * 0  # 300 is fraud, free
    assert _cost(0.0, inc) == 1.5 * 100.0 + 1.5 * 200.0  # reject everything, pay both fair ones


def test_oracle_candidates_bracket_every_distinct_cost():
    """Cost is piecewise constant in b with breaks at each incoming a, so the breakpoints plus
    the open ends must contain the minimum: a fine scan can never beat them."""
    inc = [(80.0, True), (120.0, False), (250.0, True)]
    candidates = [0.0] + sorted(a for a, _ in inc) + [float("inf")]
    best = min(_cost(c, inc) for c in candidates)
    assert best == min(_cost(b / 2, inc) for b in range(0, 1200))


def test_limit_replay_is_the_production_rule_not_a_copy():
    """At today's knobs the replay must return exactly what pricing.limit returns, including
    the branches a reimplementation drops: valuables, stated value, and the clamp to our own
    charge that pricing.decide always passes."""
    cases = [
        {"p_covered": 1.0, "median": 100.0, "sigma": 0.2, "a": 0.0},
        {"p_covered": 0.4, "median": 100.0, "sigma": 0.2, "a": 0.0},  # below REJECT_BELOW
        {"p_covered": 1.0, "median": 0.0, "sigma": 0.2, "stated_value": 500.0, "a": 0.0},
        {"p_covered": 1.0, "median": 100.0, "sigma": 0.2, "trade": "wertsachen_kunst", "a": 0.0},
        {"p_covered": 0.9, "median": 100.0, "sigma": 0.2, "a": 400.0},  # own-charge clamp binds
    ]
    for c in cases:
        est = Estimate(
            position=1,
            p_covered=c["p_covered"],
            median=c["median"],
            sigma=c["sigma"],
            stated_value=c.get("stated_value"),
            trade=c.get("trade", ""),
        )
        expected = pricing.limit(est, pricing.DEFAULT_SPREAD, own_charge=c["a"])
        assert _limit(c, pricing.REJECT_BELOW, pricing.DEFAULT_SPREAD) == expected, c


def test_limit_replay_agrees_with_pricing_on_every_real_recorded_item():
    """Guards against the replay drifting back into a hand-rolled copy of the rule. Runs over
    the real corpus so odd field combinations (absent trade, null median, a stated value with
    no median) go through the same branches production would take.

    Note this does NOT check the recorded b: the spread that produced it was per-game
    calibration that nothing persisted, and the rule has changed since. That is why the digest
    prints the replay next to the recorded total instead of subtracting one from the other.
    """
    rows = _reviewed()
    assert rows, "no reviewed games on disk to replay"
    for item, _inc in rows:
        est = Estimate(
            position=item.get("position") or 0,
            p_covered=item.get("p_covered") or 0.0,
            median=item.get("median") or 0.0,
            sigma=item.get("sigma") or 0.0,
            stated_value=item.get("stated_value"),
            kind=item.get("kind") or "service",
            trade=item.get("trade") or "",
        )
        expected = pricing.limit(est, pricing.DEFAULT_SPREAD, own_charge=item.get("a"))
        assert _limit(item, pricing.REJECT_BELOW, pricing.DEFAULT_SPREAD) == expected


def test_logs_are_resolved_per_call_not_at_import(tmp_path, monkeypatch):
    """run.py holds these modules for a whole session and review_finished() creates
    out/games.jsonl partway through it, so a path bound at import would read stale history
    for the rest of the run. Every reader goes through c2f.paths, so this covers all of them."""
    monkeypatch.chdir(tmp_path)
    assert paths.games_path() == paths.DATA / "games.jsonl"
    assert paths.runs_path() == paths.DATA / "runs.jsonl"
    live = tmp_path / "out"
    live.mkdir()
    (live / "games.jsonl").write_text(json.dumps({"items": []}) + "\n")
    (live / "runs.jsonl").write_text("\n")
    assert paths.games_path() == Path("out/games.jsonl")
    assert paths.runs_path() == Path("out/runs.jsonl")
