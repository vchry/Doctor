"""R-based performance metrics, yearly/monthly breakdowns, Calmar ratio, and scorecard."""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from typing import Any

import numpy as np

MIN_TRADES_FOR_RATIO = 30


def compute_metrics(
    r_values: list[float],
    risk_pct: float = 1.0,
    cost_r_values: list[float] | None = None,
    entry_times: list[datetime] | None = None,
) -> dict[str, Any]:
    if not r_values:
        return {
            "trades": 0,
            "win_rate": None,
            "avg_win_R": 0.0,
            "avg_loss_R": 0.0,
            "expectancy_R": 0.0,
            "profit_factor": None,
            "total_R": 0.0,
            "avg_cost_R": 0.0,
            "total_cost_R": 0.0,
            "return_pct": 0.0,
            "max_drawdown_pct": 0.0,
            "calmar_ratio": None,
            "max_losing_streak": 0,
            "worst_month": None,
            "yearly": [],
            "without_top_5_expectancy_R": None,
            "without_top_5_total_R": None,
            "equity_curve": [0.0],
            "warnings": ["No trades generated"],
        }

    arr = np.asarray(r_values, dtype=float)
    wins = arr[arr > 0]
    losses = arr[arr <= 0]
    gross_loss = float(-losses.sum())
    gross_win = float(wins.sum())

    eq = np.concatenate([[1.0], np.cumprod(1.0 + (risk_pct / 100.0) * arr)])
    peak = np.maximum.accumulate(eq)
    max_dd = float(((eq / peak) - 1.0).min() * 100.0)
    total_return_pct = float((eq[-1] - 1.0) * 100.0)

    best_streak = 0
    cur_streak = 0
    for r in arr:
        if r <= 0:
            cur_streak += 1
            best_streak = max(best_streak, cur_streak)
        else:
            cur_streak = 0

    n_trades = int(len(arr))
    if n_trades < MIN_TRADES_FOR_RATIO:
        win_rate: float | None = None
        pf_val: float | None = None
    else:
        win_rate = round(float(len(wins) / n_trades * 100.0), 2)
        pf = (gross_win / gross_loss) if gross_loss > 0 else (99.99 if gross_win > 0 else 0.0)
        pf_val = round(float(pf), 3)

    cost_arr = np.asarray(cost_r_values, dtype=float) if cost_r_values else np.zeros_like(arr)

    # Without 5 best trades
    if n_trades > 5:
        trimmed = np.sort(arr)[:-5]
        wo5_exp = round(float(trimmed.mean()), 4)
        wo5_tot = round(float(trimmed.sum()), 2)
    else:
        wo5_exp = None
        wo5_tot = None

    # Yearly, worst month, and Calmar ratio when entry_times are provided
    yearly: list[dict[str, Any]] = []
    worst_month: dict[str, Any] | None = None
    calmar: float | None = None

    if entry_times and len(entry_times) == n_trades:
        by_year: dict[int, list[float]] = defaultdict(list)
        by_month: dict[str, list[float]] = defaultdict(list)
        for dt, r_val in zip(entry_times, r_values):
            by_year[dt.year].append(r_val)
            by_month[dt.strftime("%Y-%m")].append(r_val)

        for yr in sorted(by_year):
            yr_arr = np.asarray(by_year[yr], dtype=float)
            yr_eq = np.prod(1.0 + (risk_pct / 100.0) * yr_arr) - 1.0
            yearly.append(
                {
                    "year": yr,
                    "trades": int(len(yr_arr)),
                    "total_R": round(float(yr_arr.sum()), 2),
                    "expectancy_R": round(float(yr_arr.mean()), 4),
                    "return_pct": round(float(yr_eq * 100.0), 2),
                    "profitable": bool(yr_arr.sum() > 0),
                }
            )

        if by_month:
            worst_m = min(by_month.items(), key=lambda kv: sum(kv[1]))
            worst_month = {
                "month": worst_m[0],
                "trades": len(worst_m[1]),
                "total_R": round(float(sum(worst_m[1])), 2),
            }

        span_days = max(1, (max(entry_times) - min(entry_times)).days)
        years_span = max(span_days / 365.25, 1.0 / 12.0)
        ann_ret = total_return_pct / years_span
        if max_dd < 0:
            calmar = round(float(ann_ret / abs(max_dd)), 3)

    metrics = {
        "trades": n_trades,
        "win_rate": win_rate,
        "avg_win_R": round(float(wins.mean()) if len(wins) else 0.0, 3),
        "avg_loss_R": round(float(losses.mean()) if len(losses) else 0.0, 3),
        "expectancy_R": round(float(arr.mean()), 4),
        "profit_factor": pf_val,
        "total_R": round(float(arr.sum()), 2),
        "avg_cost_R": round(float(cost_arr.mean()), 4),
        "total_cost_R": round(float(cost_arr.sum()), 2),
        "return_pct": round(total_return_pct, 2),
        "max_drawdown_pct": round(max_dd, 2),
        "calmar_ratio": calmar,
        "max_losing_streak": int(best_streak),
        "worst_month": worst_month,
        "yearly": yearly,
        "without_top_5_expectancy_R": wo5_exp,
        "without_top_5_total_R": wo5_tot,
        "equity_curve": [round(float(x), 3) for x in np.concatenate([[0.0], np.cumsum(arr)])],
    }
    metrics["warnings"] = honest_warnings(metrics)
    return metrics


def honest_warnings(metrics: dict[str, Any], min_trades: int = 100) -> list[str]:
    warnings: list[str] = []
    if metrics["trades"] < min_trades:
        warnings.append(
            f"Small sample ({metrics['trades']} trades < {min_trades}) — not enough to trust"
        )
    if metrics["expectancy_R"] <= 0:
        warnings.append("NO EDGE after costs (expectancy <= 0R)")
    return warnings


def passes_gate_1(in_sample: dict[str, Any], out_of_sample: dict[str, Any], all_stats: dict[str, Any]) -> bool:
    pf = out_of_sample.get("profit_factor")
    return (
        all_stats.get("trades", 0) >= 100
        and in_sample.get("expectancy_R", 0.0) > 0.0
        and out_of_sample.get("expectancy_R", 0.0) > 0.0
        and pf is not None
        and pf >= 1.3
    )


def evaluate_scorecard(
    all_stats: dict[str, Any],
    oldest_stats: dict[str, Any],
    middle_stats: dict[str, Any],
    vault_stats: dict[str, Any],
) -> dict[str, Any]:
    """Evaluate fixed scorecard criteria from docs/scorecard.md."""
    profitable_years = sum(1 for y in all_stats.get("yearly", []) if y.get("profitable"))
    pf_vault = vault_stats.get("profit_factor")
    wo5_exp = all_stats.get("without_top_5_expectancy_R")

    checks = {
        "trades_200_plus": all_stats.get("trades", 0) >= 200,
        "oldest_positive": oldest_stats.get("expectancy_R", 0.0) > 0.0,
        "middle_positive": middle_stats.get("expectancy_R", 0.0) > 0.0,
        "vault_positive": vault_stats.get("expectancy_R", 0.0) > 0.0,
        "profit_factor_1_3_plus": pf_vault is not None and pf_vault >= 1.3,
        "max_dd_25_or_less": abs(all_stats.get("max_drawdown_pct", 0.0)) <= 25.0,
        "profitable_3_of_4_years": profitable_years >= 3,
        "positive_without_top_5": wo5_exp is not None and wo5_exp > 0.0,
    }
    return {
        "passed": all(checks.values()),
        "profitable_years": profitable_years,
        "total_years": len(all_stats.get("yearly", [])),
        "checks": checks,
    }


def evaluate_pre_vault_scorecard(
    pre_vault_stats: dict[str, Any],
    oldest_stats: dict[str, Any],
    middle_stats: dict[str, Any],
) -> dict[str, Any]:
    """Pre-vault scorecard (OLDEST+MIDDLE only) per Part A.4."""
    yr_map = {y["year"]: y.get("profitable", False) for y in pre_vault_stats.get("yearly", [])}
    pos_23_25 = sum(1 for y in (2023, 2024, 2025) if yr_map.get(y, False))
    pf_val = pre_vault_stats.get("profit_factor")
    wo5_exp = pre_vault_stats.get("without_top_5_expectancy_R")

    checks = {
        "trades_200_plus": pre_vault_stats.get("trades", 0) >= 200,
        "oldest_positive": oldest_stats.get("expectancy_R", 0.0) > 0.0,
        "middle_positive": middle_stats.get("expectancy_R", 0.0) > 0.0,
        "profit_factor_1_3_plus": pf_val is not None and pf_val >= 1.3,
        "max_dd_25_or_less": abs(pre_vault_stats.get("max_drawdown_pct", 0.0)) <= 25.0,
        "positive_2_of_3_years_23_25": pos_23_25 >= 2,
        "positive_without_top_5": wo5_exp is not None and wo5_exp > 0.0,
    }
    return {
        "passed": all(checks.values()),
        "positive_years_23_25": pos_23_25,
        "checks": checks,
    }
