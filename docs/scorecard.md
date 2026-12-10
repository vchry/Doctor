# SetupScout Strategy Scorecard

These pass criteria and daily risk-control rules are **fixed once and never tuned**. A strategy + symbol + timeframe combination must pass **every** criterion below on net-of-cost backtest results before moving to Gate 2 (live paper trading).

## Pass Criteria (All Required)

1. **Sample size**: `200+` simulated trades overall.
2. **Three-period consistency**: Positive net expectancy (`> 0R/trade`) in **all three** chronological periods:
   - **Oldest** (first 40% of trades)
   - **Middle** (next 30% of trades)
   - **Vault** (final 30% out-of-sample trades)
3. **Profit factor**: `1.3+` (out-of-sample / vault).
4. **Max drawdown**: `25%` or less at `1%` fixed risk per trade.
5. **Calendar-year consistency**: Profitable (`> 0R`) in at least **3 of 4** calendar years.
6. **Outlier resilience**: Still positive net expectancy (`> 0R/trade`) after removing the **5 best trades**.

## Fixed Daily Risk-Control Rules (Never Tuned)

- **Max 2 trades per day** per strategy/symbol.
- **Stop for the day after losing `2R`** (cumulative realized R for that day `<= -2.0R`).

Backtest reports must always display:
- Yearly results (trades, total R, expectancy, return %)
- Calmar ratio (annualized return % / |max drawdown %|)
- Worst month (`YYYY-MM`, total R)
- Effect of the fixed daily rules (`max 2 trades/day` and `stop after losing 2R`)
