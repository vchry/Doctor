#!/usr/bin/env python3
"""Run batch backtests on stored SQLite candles with vault protection & scorecard."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.data.store import CandleStore
from app.db import init_db
from app.engine.backtest import run_strategy_backtest
from app.engine.costs import CostModel
from app.settings import get_settings
from app.strategies.registry import load_strategies

HYPOTHESIS_STRATEGIES = [
    "orb_trail",
    "orb_wide",
    "late_momentum",
    "cost_filter_orb",
    "cost_filter_failed_orb",
    "cost_filter_ema_pullback",
    "cost_filter_cpr_breakout",
    "orb_trend",
]


def _fmt_pct(val: float | None) -> str:
    return f"{val:.1f}%" if val is not None else "n/a"


def _fmt_pf(val: float | None) -> str:
    return f"{val:.2f}" if val is not None else "n/a"


def _fmt_num(val: float | None, suffix: str = "") -> str:
    return f"{val:.2f}{suffix}" if val is not None else "n/a"


def print_block(title: str, m: dict) -> None:
    print(f"\n== {title} ==")
    print(
        f"  trades {m['trades']} | win rate {_fmt_pct(m['win_rate'])} | "
        f"expectancy {m['expectancy_R']:+.3f}R | PF {_fmt_pf(m['profit_factor'])} | "
        f"cost {m.get('avg_cost_R', 0.0):.3f}R/tr"
    )
    wm = m.get("worst_month")
    wm_str = f"{wm['month']} ({wm['total_R']:+.2f}R)" if wm else "n/a"
    wo5 = m.get("without_top_5_expectancy_R")
    wo5_str = f"{wo5:+.3f}R" if wo5 is not None else "n/a"
    print(
        f"  maxDD {m['max_drawdown_pct']:.1f}% | Calmar {_fmt_num(m.get('calmar_ratio'))} | "
        f"worst month {wm_str} | ex-top5 exp {wo5_str}"
    )
    if m.get("yearly"):
        print("  yearly: " + " | ".join(f"{y['year']}: {y['total_R']:+.1f}R ({y['trades']}tr)" for y in m["yearly"]))


def main() -> None:
    ap = argparse.ArgumentParser(description="Run SetupScout backtests.")
    ap.add_argument("--strategy", default="all", help="Strategy name, 'all', or 'hypotheses'")
    ap.add_argument("--symbol", default="NIFTY", help="NIFTY, BANKNIFTY, or ALL")
    ap.add_argument("--timeframe", default="5m", choices=["5m", "15m"])
    ap.add_argument("--vault", action="store_true", help="Open the VAULT period (logged to docs/vault_log.md)")
    ap.add_argument("--save", action="store_true", help="Save run to backtest_runs table")
    args = ap.parse_args()

    cfg = get_settings()
    init_db()
    store = CandleStore(settings=cfg)
    strats = load_strategies(cfg, only_enabled=False)

    if args.strategy == "hypotheses":
        names = [n for n in HYPOTHESIS_STRATEGIES if n in strats]
    elif args.strategy == "all":
        names = [n for n in strats if n not in HYPOTHESIS_STRATEGIES]
    else:
        names = [args.strategy]

    symbols = ["NIFTY", "BANKNIFTY"] if args.symbol.upper() == "ALL" else [args.symbol.upper()]
    costs = CostModel.from_settings(cfg)
    zero_costs = CostModel(
        cost_bps_round_trip=0.0,
        slippage_bps_per_side=0.0,
        min_risk_bps=costs.min_risk_bps,
        risk_pct_per_trade=costs.risk_pct_per_trade,
    )

    summary_rows = []
    for sym in symbols:
        df = store.get_candles(sym, args.timeframe)
        if df.empty:
            print(f"No {args.timeframe} candles in SQLite for {sym}.")
            continue
        df_15m = store.get_candles(sym, "15m")

        for name in names:
            if name not in strats:
                print(f"Unknown strategy: {name}")
                continue
            res = run_strategy_backtest(
                strats[name],
                sym,
                args.timeframe,
                df,
                costs=costs,
                settings=cfg,
                save_to_db=args.save,
                include_vault=args.vault,
                log_research=True,
                extra_15m_df=df_15m,
            )
            gross_res = run_strategy_backtest(
                strats[name],
                sym,
                args.timeframe,
                df,
                costs=zero_costs,
                settings=cfg,
                save_to_db=False,
                include_vault=False,
                log_research=False,
                extra_15m_df=df_15m,
            )

            print_block(f"{name} ({sym} {args.timeframe} PRE-VAULT)", res["pre_vault"])
            print_block(f"{name} OLDEST", res["oldest"])
            print_block(f"{name} MIDDLE", res["middle"])
            if args.vault and res["vault"] is not None:
                print_block(f"{name} VAULT", res["vault"])
            else:
                print("  vault: not opened")

            pv_sc = res["pre_vault_scorecard"]
            summary_rows.append(
                {
                    "idea": name,
                    "symbol": sym,
                    "trades": res["pre_vault"]["trades"],
                    "gross_expR": gross_res["pre_vault"]["expectancy_R"],
                    "oldest_expR": res["oldest"]["expectancy_R"],
                    "middle_expR": res["middle"]["expectancy_R"],
                    "PF": _fmt_pf(res["pre_vault"]["profit_factor"]),
                    "avg_cost_R": res["pre_vault"].get("avg_cost_R", 0.0),
                    "maxDD%": res["pre_vault"]["max_drawdown_pct"],
                    "yrs_pos": f"{pv_sc['positive_years_23_25']}/3",
                    "pre_vault": "PASS" if pv_sc["passed"] else "FAIL",
                    "vault_tr": res["vault"]["trades"] if res["vault"] else "not opened",
                    "vault_expR": res["vault"]["expectancy_R"] if res["vault"] else "not opened",
                    "vault_PF": _fmt_pf(res["vault"]["profit_factor"]) if res["vault"] else "not opened",
                }
            )

    if summary_rows:
        print("\n== Summary Table ==")
        print(pd.DataFrame(summary_rows).to_string(index=False))


if __name__ == "__main__":
    main()
