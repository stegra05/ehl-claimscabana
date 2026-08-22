"""Walk-forward replay for the robust strategy changes.

Reviewer costs are exact because every historical incoming charge has a fair/fraud verdict.
Counterfactual issuer income is not identifiable, so the report gives a proven-fair lower
bound and three cap-aware fraud-acceptance sensitivities. Calibration for game g uses only
games before g. Run off the case clock with ``python -m c2f.strategy_backtest``.
"""

from __future__ import annotations

import json
import math
import statistics
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
from scipy.stats import norm

from c2f import calibrate, pricing
from c2f.models import Estimate, LineItem, Submission, ValueScenario

GAMES = Path("out/games.jsonl")
RUNS = Path("out/runs.jsonl")
HI_RATIO = 1.61
CAP_FLOOR = 2000.0
MIN_TRAIN_GAMES = 3
HOLDOUT_TRAIN_GAMES = 20
CAP_SWEEP = (500, 750, 1000, 1500, 2000, 2500, 3000, 3500, 5000, 7500, 10000, 15000)
_SCENARIO_GRID = np.linspace(-1.6, 0.7, 600)


@dataclass(frozen=True)
class ReplayItem:
    game: int
    opponents: int
    row: dict
    item: LineItem
    raw: Estimate


@dataclass(frozen=True)
class Score:
    income: float
    cost: float
    net: float


@dataclass(frozen=True)
class Comparison:
    games: int
    items: int
    gain: float
    mean_gain: float
    median_gain: float
    wins: int
    losses: int
    worst_game: float
    best_game: float


def load_games(path: Path = GAMES) -> list[dict]:
    if not path.exists():
        return []
    return sorted(
        [json.loads(line) for line in path.read_text().splitlines() if line.strip()],
        key=lambda game: game["game_id"],
    )


def load_runs(path: Path = RUNS) -> dict[int, dict]:
    if not path.exists():
        return {}
    out = {}
    for line in path.read_text().splitlines():
        run = json.loads(line)
        if run.get("game_id", 0) > 0 and run.get("submit_response") and run.get("assessment_raw"):
            out[run["game_id"]] = run
    return out


def _estimate(row: dict) -> Estimate | None:
    if any(row.get(name) is None for name in ("median", "p_covered", "sigma")):
        return None
    return Estimate(
        position=row["position"],
        p_covered=row["p_covered"],
        median=row["median"],
        sigma=row["sigma"],
        stated_value=row.get("stated_value"),
        kind=row.get("kind") or "service",
        trade=row.get("trade") or "",
        reasoning=row.get("reasoning") or "",
    )


def replay_items(game: dict) -> list[ReplayItem]:
    out = []
    for row in game.get("items", []):
        estimate = _estimate(row)
        if estimate is None:
            continue
        out.append(
            ReplayItem(
                game=game["game_id"],
                opponents=game.get("n_opp") or 1,
                row=row,
                item=LineItem(
                    position=row["position"],
                    description=row.get("description") or "",
                    quantity=row.get("quantity") or 1,
                    unit=row.get("unit") or "",
                ),
                raw=estimate,
            )
        )
    return out


def _weighted_quantile(values: list[tuple[float, float]], quantile: float) -> float:
    ordered = sorted((value, weight) for value, weight in values if value >= 0 and weight > 0)
    total = sum(weight for _, weight in ordered)
    target = total * quantile
    cumulative = 0.0
    for value, weight in ordered:
        cumulative += weight
        if cumulative >= target:
            return value
    return ordered[-1][0] if ordered else 0.0


def _mode(values: list[str]) -> str:
    first_seen = list(dict.fromkeys(value for value in values if value))
    return max(first_seen, key=values.count) if first_seen else ""


def _coverage(row: dict) -> float:
    factors = [
        row.get("p_event_covered"),
        row.get("p_item_related"),
        row.get("p_scope_payable"),
    ]
    if all(value is not None for value in factors):
        return float(min(factors))
    return float(row.get("p_covered") or 0.0)


def scenario_estimates(run: dict) -> dict[int, Estimate]:
    voices: list[tuple[str, list[dict]]] = []
    for voice in run.get("assessment_raw", []):
        try:
            rows = voice["items"]
            if not rows or any("position" not in row for row in rows):
                continue
        except (KeyError, TypeError, ValueError):
            continue
        voices.append((voice.get("model") or "unknown", rows))
    if len(voices) < 2 or len({len(rows) for _, rows in voices}) != 1:
        return {}
    families = list(dict.fromkeys(family for family, _ in voices))
    out = {}
    for row_index in range(len(voices[0][1])):
        family_coverage = []
        family_stated = []
        family_kinds = []
        family_trades = []
        scenarios = []
        reasoning = []
        for family in families:
            rows = [rows[row_index] for name, rows in voices if name == family]
            family_coverage.append(statistics.mean(_coverage(row) for row in rows))
            stated = [row.get("stated_value") for row in rows if row.get("stated_value")]
            family_stated.append(stated[0] if len(stated) * 2 >= len(rows) else None)
            family_kinds.append(_mode([row.get("kind") or "service" for row in rows]))
            family_trades.append(_mode([row.get("trade") or "" for row in rows]))
            voice_weight = 1 / len(families) / len(rows)
            for row in rows:
                reasoning.append(row.get("reasoning") or row.get("reason") or "")
                for field, probability in (
                    ("price_p10", 0.2),
                    ("price_median", 0.6),
                    ("price_p90", 0.2),
                ):
                    scenarios.append(
                        ValueScenario(
                            value=float(row[field]), probability=probability * voice_weight
                        )
                    )
        weighted = [(scenario.value, scenario.probability) for scenario in scenarios]
        low = _weighted_quantile(weighted, 0.1)
        median = _weighted_quantile(weighted, 0.5)
        high = _weighted_quantile(weighted, 0.9)
        sigma = 0.5
        if low > 0 and high > 0:
            sigma = min(max(math.log(high / low) / (2 * 1.2816), 0.2), 0.5)
        stated = [value for value in family_stated if value]
        position = voices[0][1][row_index]["position"]
        out[position] = Estimate(
            position=position,
            p_covered=statistics.mean(family_coverage),
            median=round(median, 2),
            sigma=sigma,
            stated_value=stated[0] if len(stated) * 2 >= len(families) else None,
            kind=_mode(family_kinds) or "service",
            trade=_mode(family_trades),
            scenarios=scenarios,
            reasoning=" | ".join(reasoning),
        )
    return out


def samples_from_games(games: list[dict]) -> list[calibrate.CalibrationSample]:
    out = []
    for game in games:
        for row in game.get("items", []):
            interval = calibrate.residual_interval(row)
            if interval is None:
                continue
            trade = calibrate.infer_trade(row.get("description") or "", row.get("trade") or "")
            out.append(
                calibrate.CalibrationSample(
                    kind=row.get("kind") or "service",
                    trade=trade,
                    unit=calibrate.unit_class(row.get("unit") or ""),
                    interval=interval,
                )
            )
    return out


def _legacy_limit(est: Estimate, spread: float, own_charge: float) -> float:
    if est.median <= 0:
        return 0.0
    if est.stated_value:
        return round(est.stated_value * (1 + pricing.STATED_LIMIT_MARGIN), 2)
    if est.p_covered <= pricing.REJECT_BELOW:
        return 0.0
    if est.trade == "wertsachen_kunst":
        return round(est.median * 4, 2)
    effective_spread = min(spread, pricing.SPREAD_CAP)
    quantile = pricing.REJECT_BELOW / est.p_covered
    base = round(float(est.median * np.exp(-effective_spread * norm.ppf(quantile))), 2)
    return max(base, own_charge) if est.p_covered >= 0.5 else base


def legacy_decide(estimates: list[Estimate], spread: float) -> list[Submission]:
    uninsured = bool(estimates) and all(
        estimate.p_covered < pricing.CHARGE_MIN_P_COVERED for estimate in estimates
    )
    out = []
    for estimate in estimates:
        charge = pricing.charge(estimate, uninsured_case=uninsured)
        out.append(
            Submission(
                position=estimate.position,
                charge=charge,
                limit=_legacy_limit(estimate, spread, charge),
            )
        )
    return out


def _scenario_charge(est: Estimate, uninsured: bool) -> float:
    if uninsured or not est.scenarios or est.p_covered < pricing.CHARGE_MIN_P_COVERED:
        return pricing.charge(est, uninsured_case=uninsured)
    if est.stated_value:
        return round(est.stated_value, 2)
    values = np.asarray([scenario.value for scenario in est.scenarios if scenario.value > 0])
    weights = np.asarray([scenario.probability for scenario in est.scenarios if scenario.value > 0])
    if not len(values) or weights.sum() <= 0 or est.median <= 0:
        return pricing.charge(est, uninsured_case=uninsured)
    weights = weights / weights.sum()
    log_a = math.log(est.median) + _SCENARIO_GRID
    excess = log_a[:, None] - np.log(values)[None, :]
    p_paid = np.where(excess <= 0, 1.0, norm.sf(excess, loc=-0.05, scale=0.3))
    income = np.exp(log_a) * (p_paid @ weights)
    return round(float(np.exp(log_a[np.argmax(income)])), 2)


def _scenario_limit(est: Estimate, own_charge: float, guarded: bool) -> float:
    if est.median <= 0:
        return 0.0
    if est.stated_value:
        return round(est.stated_value * (1 + pricing.STATED_LIMIT_MARGIN), 2)
    if est.p_covered <= pricing.REJECT_BELOW:
        return 0.0
    total = sum(s.probability for s in est.scenarios if s.value > 0)
    candidates = []
    if total > 0:
        for value in sorted({s.value for s in est.scenarios if s.value > 0}):
            survival = (
                sum(s.probability for s in est.scenarios if s.value >= value and s.value > 0)
                / total
            )
            if est.p_covered * survival >= pricing.REJECT_BELOW:
                candidates.append(value)
    limit = max(candidates) if candidates else 0.0
    if est.p_covered >= 0.5:
        limit = max(limit, own_charge)
    if guarded:
        limit = min(limit, pricing.MAX_UNSTATED_LIMIT)
    return round(limit, 2)


def scenario_decide(estimates: list[Estimate], _spread: float, guarded: bool) -> list[Submission]:
    uninsured = bool(estimates) and all(
        estimate.p_covered < pricing.CHARGE_MIN_P_COVERED for estimate in estimates
    )
    out = []
    for estimate in estimates:
        charge = _scenario_charge(estimate, uninsured)
        limit = _scenario_limit(estimate, charge, guarded)
        out.append(Submission(position=estimate.position, charge=charge, limit=limit))
    return out


def reviewer_cost(row: dict, limit: float) -> float:
    return sum(
        incoming["a"]
        if incoming["a"] <= limit
        else (1.5 * incoming["a"] if incoming["verdict"] == "fair" else 0.0)
        for incoming in row.get("incoming", [])
        if incoming.get("a") is not None
    )


def fair_probability(row: dict, charge: float, proven_only: bool) -> float:
    lower = row.get("t_lo") or 0.0
    upper = row.get("t_hi")
    if charge <= 0 or lower <= 0:
        return 0.0
    if charge <= lower:
        return 1.0
    if proven_only:
        return 0.0
    upper = upper or lower * HI_RATIO
    if charge >= upper:
        return 0.0
    return 1 - math.log(charge / lower) / math.log(upper / lower)


def issuer_income(item: ReplayItem, charge: float, fraud_share: float) -> float:
    fair = fair_probability(item.row, charge, proven_only=fraud_share == 0)
    anchor = item.row.get("t_lo") or item.raw.median
    rate = 0.0
    if charge > 0 and anchor > 0 and fraud_share > 0:
        rate = fraud_share * norm.sf(math.log(charge / anchor), loc=0.0, scale=0.8)
    cap = max(CAP_FLOOR, 4 * (item.row.get("t_lo") or 0.0))
    fraud_payment = min(charge, cap)
    return item.opponents * (charge * fair + fraud_payment * (1 - fair) * rate)


def score_game(items: list[ReplayItem], submissions: list[Submission], fraud_share: float) -> Score:
    by_position = {submission.position: submission for submission in submissions}
    income = cost = 0.0
    for item in items:
        submission = by_position[item.item.position]
        income += issuer_income(item, submission.charge, fraud_share)
        cost += reviewer_cost(item.row, submission.limit)
    return Score(income, cost, income - cost)


def compare(base: dict[int, Score], candidate: dict[int, Score], items: int) -> Comparison:
    games = sorted(set(base) & set(candidate))
    gains = [candidate[game].net - base[game].net for game in games]
    if not gains:
        return Comparison(0, items, 0.0, 0.0, 0.0, 0, 0, 0.0, 0.0)
    return Comparison(
        games=len(games),
        items=items,
        gain=round(float(sum(gains)), 2),
        mean_gain=round(float(statistics.mean(gains)), 2),
        median_gain=round(float(statistics.median(gains)), 2),
        wins=int(sum(gain > 0.01 for gain in gains)),
        losses=int(sum(gain < -0.01 for gain in gains)),
        worst_game=round(float(min(gains)), 2),
        best_game=round(float(max(gains)), 2),
    )


def _tail_guard(estimates: list[Estimate], submissions: list[Submission]) -> list[Submission]:
    return [
        submission.model_copy(
            update={
                "limit": submission.limit
                if estimate.stated_value
                else min(submission.limit, pricing.MAX_UNSTATED_LIMIT)
            }
        )
        for estimate, submission in zip(estimates, submissions, strict=True)
    ]


def _fixed_holdout(
    train: list[dict],
    test: list[dict],
    scenario_map: dict[int, dict[int, Estimate]],
    fraud_share: float,
) -> dict:
    point = calibrate.calibration(games=train)
    censored = calibrate.calibration_from_samples(samples_from_games(train))
    scores: dict[str, dict[int, Score]] = {
        "legacy": {},
        "tail_guard": {},
        "censored": {},
        "family_weighted": {},
        "value_scenarios": {},
        "combined": {},
    }
    full_items = scenario_items = 0
    for game in test:
        items = replay_items(game)
        if not items:
            continue
        point_estimates = [point.apply(item.raw, item.item) for item in items]
        censored_estimates = [censored.apply(item.raw, item.item) for item in items]
        legacy = legacy_decide(point_estimates, point.spread)
        scores["legacy"][game["game_id"]] = score_game(items, legacy, fraud_share)
        scores["tail_guard"][game["game_id"]] = score_game(
            items, _tail_guard(point_estimates, legacy), fraud_share
        )
        scores["censored"][game["game_id"]] = score_game(
            items, legacy_decide(censored_estimates, censored.spread), fraud_share
        )
        full_items += len(items)
        scenarios = scenario_map.get(game["game_id"], {})
        if not scenarios or any(item.item.position not in scenarios for item in items):
            continue
        family = [
            point.apply(
                scenarios[item.item.position].model_copy(update={"scenarios": []}), item.item
            )
            for item in items
        ]
        point_scenarios = [point.apply(scenarios[item.item.position], item.item) for item in items]
        censored_scenarios = [
            censored.apply(scenarios[item.item.position], item.item) for item in items
        ]
        scores["family_weighted"][game["game_id"]] = score_game(
            items, legacy_decide(family, point.spread), fraud_share
        )
        scores["value_scenarios"][game["game_id"]] = score_game(
            items, scenario_decide(point_scenarios, point.spread, guarded=False), fraud_share
        )
        scores["combined"][game["game_id"]] = score_game(
            items, scenario_decide(censored_scenarios, censored.spread, guarded=True), fraud_share
        )
        scenario_items += len(items)
    base = scores["legacy"]
    return {
        "full": {
            name: asdict(compare(base, scores[name], full_items))
            for name in ("tail_guard", "censored")
        },
        "scenario_subset": {
            name: asdict(compare(base, scores[name], scenario_items))
            for name in ("family_weighted", "value_scenarios", "combined")
        },
    }


def actual_guard_gain(history: list[dict], cap: float) -> float:
    gain = 0.0
    for game in history:
        for row in game.get("items", []):
            old_limit = row.get("b") or 0.0
            new_limit = old_limit if row.get("stated_value") else min(old_limit, cap)
            gain += reviewer_cost(row, old_limit) - reviewer_cost(row, new_limit)
    return gain


def evaluate(games: list[dict] | None = None, runs: dict[int, dict] | None = None) -> dict:
    history = load_games() if games is None else games
    run_map = load_runs() if runs is None else runs
    scenario_map = {game_id: scenario_estimates(run) for game_id, run in run_map.items()}
    results = {}
    for fraud_share in (0.0, 0.2, 0.4):
        scores: dict[str, dict[int, Score]] = {
            "legacy": {},
            "tail_guard": {},
            "censored": {},
            "family_weighted": {},
            "value_scenarios": {},
            "combined": {},
        }
        full_items = scenario_items = 0
        for index in range(MIN_TRAIN_GAMES, len(history)):
            train, game = history[:index], history[index]
            items = replay_items(game)
            if not items:
                continue
            point = calibrate.calibration(games=train)
            censored = calibrate.calibration_from_samples(samples_from_games(train))
            point_estimates = [point.apply(item.raw, item.item) for item in items]
            censored_estimates = [censored.apply(item.raw, item.item) for item in items]
            legacy = legacy_decide(point_estimates, point.spread)
            tail = _tail_guard(point_estimates, legacy)
            censored_submissions = legacy_decide(censored_estimates, censored.spread)
            scores["legacy"][game["game_id"]] = score_game(items, legacy, fraud_share)
            scores["tail_guard"][game["game_id"]] = score_game(items, tail, fraud_share)
            scores["censored"][game["game_id"]] = score_game(
                items, censored_submissions, fraud_share
            )
            full_items += len(items)

            scenarios = scenario_map.get(game["game_id"], {})
            if not scenarios or any(item.item.position not in scenarios for item in items):
                continue
            family = [
                point.apply(
                    scenarios[item.item.position].model_copy(update={"scenarios": []}), item.item
                )
                for item in items
            ]
            point_scenarios = [
                point.apply(scenarios[item.item.position], item.item) for item in items
            ]
            censored_scenarios = [
                censored.apply(scenarios[item.item.position], item.item) for item in items
            ]
            scores["family_weighted"][game["game_id"]] = score_game(
                items, legacy_decide(family, point.spread), fraud_share
            )
            scenario_submissions = scenario_decide(point_scenarios, point.spread, guarded=False)
            combined = scenario_decide(censored_scenarios, censored.spread, guarded=True)
            scores["value_scenarios"][game["game_id"]] = score_game(
                items, scenario_submissions, fraud_share
            )
            scores["combined"][game["game_id"]] = score_game(items, combined, fraud_share)
            scenario_items += len(items)

        baseline = scores["legacy"]
        results[str(fraud_share)] = {
            "full": {
                name: asdict(compare(baseline, scores[name], full_items))
                for name in ("tail_guard", "censored")
            },
            "scenario_subset": {
                name: asdict(compare(baseline, scores[name], scenario_items))
                for name in ("family_weighted", "value_scenarios", "combined")
            },
        }
    cap_sweep = {str(cap): round(actual_guard_gain(history, cap), 2) for cap in CAP_SWEEP}
    split = min(HOLDOUT_TRAIN_GAMES, len(history))
    train, test = history[:split], history[split:]
    selected_cap = max(CAP_SWEEP, key=lambda cap: (actual_guard_gain(train, cap), -cap))
    holdout = {
        str(fraud_share): _fixed_holdout(train, test, scenario_map, fraud_share)
        for fraud_share in (0.0, 0.2, 0.4)
    }
    by_game = {}
    for game in history:
        gain = actual_guard_gain([game], pricing.MAX_UNSTATED_LIMIT)
        if abs(gain) > 0.01:
            by_game[str(game["game_id"])] = round(gain, 2)
    best_game = max(by_game, key=by_game.get) if by_game else None
    gain_without_best = actual_guard_gain(
        [game for game in history if str(game["game_id"]) != best_game],
        pricing.MAX_UNSTATED_LIMIT,
    )
    return {
        "games": len(history),
        "coverage_factorization": "not backtestable: historical voices contain only p_covered",
        "issuer_sensitivity": {
            "fraud_scales": [0.0, 0.2, 0.4],
            "acceptance_at_value_anchor": [0.0, 0.1, 0.2],
            "note": "illustrative counterfactuals, not confidence bounds",
        },
        "exact_submitted_tail_guard": {
            "cap": pricing.MAX_UNSTATED_LIMIT,
            "gain": round(actual_guard_gain(history, pricing.MAX_UNSTATED_LIMIT), 2),
            "nonzero_games": by_game,
            "gain_without_best_game": round(gain_without_best, 2),
            "evidence": "retrospective; EUR 3000 was selected after observing game 27",
            "cap_sweep": cap_sweep,
            "holdout": {
                "train_games": len(train),
                "test_games": len(test),
                "cap_selected_on_train": selected_cap,
                "train_gain": round(actual_guard_gain(train, selected_cap), 2),
                "test_gain": round(actual_guard_gain(test, selected_cap), 2),
                "cap_3000_posthoc_test_gain": round(
                    actual_guard_gain(test, pricing.MAX_UNSTATED_LIMIT), 2
                ),
                "note": "only cap_selected_on_train is a genuine held-out choice",
            },
        },
        "limitations": [
            "b is a threshold per incoming charge, not an aggregate spend cap",
            "the EUR 3000 gain is entirely one game and becomes zero without it",
            "stated-value exemptions depend on the assessment identifying an exact value",
            "no completed game has tested the guard in a live submission",
        ],
        "expanding_walk_forward": results,
        "fixed_holdout_after_game_20": holdout,
    }


def main() -> None:
    print(json.dumps(evaluate(), indent=2))


if __name__ == "__main__":
    main()
