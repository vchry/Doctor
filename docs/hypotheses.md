# Hypotheses (Fixed Settings, Run Once, No Tuning)

Universe: `NIFTY` and `BANKNIFTY`, `5m` candles, signals on closed candles only, entry at next candle open, stop checked before target, max 1 trade/day, no entries after `14:45`, exit at `15:15` candle open unless stated. Costs: `8 bps` round-trip, `1 bps` slippage per side.

## H1 `orb_trail`
- Opening range `09:15-09:30`.
- Signal = first `5m` close outside the range.
- Stop = opposite side of range. No target.
- After `+1R`, move stop to entry; then trail at the lowest low (long) / highest high (short) of the previous 3 closed `5m` candles.
- Exit at stop/trail or `15:15`.

## H2 `orb_wide`
- Existing `orb` logic and exits (`2R` target), only when opening range width `>= 75th` percentile of the previous 60 trading days' opening range widths.

## H3 `late_momentum`
- `r1 = close of the 09:40 candle / previous day close - 1`.
- Skip if `|r1| < 0.10%`.
- Enter at the `15:00` candle open in the direction of `r1`; stop `0.30%` adverse (`1R = 0.30%` of entry); no target; exit at the close of the `15:25` candle.

## H4 `cost_filter`
- Existing strategies `orb`, `failed_orb`, `ema_pullback`, `cpr_breakout` unchanged, but skip any trade whose `cost + slippage` exceeds `0.25R`.

## H5 `orb_trend`
- Existing `orb` logic and exits (`2R` target); long only if `15m EMA9 > EMA20` at signal time AND `previous day close > previous day open`; short only if the opposite on both.
