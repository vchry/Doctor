import type { SignalCardData } from "../lib/types";

interface Props {
  symbol: string;
  signal: SignalCardData | null;
  onAction: (signalId: number, taken: boolean) => void;
}

export function SignalCard({ symbol, signal, onAction }: Props) {
  if (!signal) {
    return (
      <div className="signal-card-empty">
        <strong>{symbol}</strong> — No setup right now. Quiet is valid.
      </div>
    );
  }

  const isLong = signal.side === "LONG";
  const riskPts = Math.abs(signal.entry_trigger - signal.stop);
  const targetPts = Math.abs(signal.target - signal.entry_trigger);
  const oos = signal.oos_stats;
  const guide = signal.option_guide;

  return (
    <div className="signal-card">
      <div className="signal-card-head">
        <div className="signal-card-title">
          <span>{signal.symbol}</span>
          <span className={`badge ${isLong ? "badge-long" : "badge-short"}`}>
            {isLong ? "▲ LONG" : "▼ SHORT"}
          </span>
          <span className="badge badge-muted">{signal.timeframe}</span>
          <span className="badge badge-muted">{signal.status}</span>
        </div>
        <div className="signal-score">score {signal.score}</div>
      </div>

      <div className="signal-rows">
        <div className="signal-row">
          <span className="signal-label">
            {isLong ? "Enter above" : "Enter below"}
          </span>
          <span className="mono">
            {signal.entry_trigger.toLocaleString("en-IN")} (valid until{" "}
            {signal.valid_until.slice(11, 16)}, skip if &gt; {signal.max_slippage_pts} pts slip)
          </span>
        </div>
        <div className="signal-row">
          <span className="signal-label">Stop-loss</span>
          <span className="mono">
            {signal.stop.toLocaleString("en-IN")} (-{riskPts.toFixed(1)} pts)
          </span>
        </div>
        <div className="signal-row">
          <span className="signal-label">Target</span>
          <span className="mono">
            {signal.target.toLocaleString("en-IN")} (+{targetPts.toFixed(1)} pts, {signal.rr_target}R)
          </span>
        </div>
        {signal.trail && (
          <div className="signal-row">
            <span className="signal-label">Trail</span>
            <span>
              Move SL to entry at +{signal.trail.breakeven_at_r}R, then trail{" "}
              {signal.trail.trail_bars} candles
            </span>
          </div>
        )}
        <div className="signal-row">
          <span className="signal-label">Why</span>
          <span>{signal.notes || signal.strategy}</span>
        </div>
        <div className="signal-row">
          <span className="signal-label">History</span>
          <span>
            {oos && oos.trades ? (
              <>
                {signal.strategy}: {oos.trades} trades OOS, win{" "}
                {oos.win_rate != null ? `${oos.win_rate.toFixed(0)}%` : "n/a"}, expectancy{" "}
                {(oos.expectancy_R ?? 0) >= 0 ? "+" : ""}
                {(oos.expectancy_R ?? 0).toFixed(2)}R{" "}
                {oos.trades < 100 && <span className="badge badge-warn">small sample</span>}
              </>
            ) : (
              <span className="badge badge-warn">No OOS backtest saved yet</span>
            )}
          </span>
        </div>
        {guide && (
          <div className="signal-row">
            <span className="signal-label">Option guide</span>
            <span>
              {guide.trading_symbol}
              {guide.live_premium !== null && guide.approx_sl !== null
                ? ` ~ prem ${guide.live_premium}, approx SL ${guide.approx_sl}`
                : ""}{" "}
              (approximate)
            </span>
          </div>
        )}
      </div>

      <div className="signal-actions">
        <button
          className="btn btn-long"
          onClick={() => onAction(signal.id, true)}
          disabled={signal.manual_trade?.taken === true}
        >
          {signal.manual_trade?.taken ? "Logged: I took this trade" : "I took this trade"}
        </button>
        <button
          className="btn btn-short"
          onClick={() => onAction(signal.id, false)}
          disabled={signal.status === "SKIPPED"}
        >
          {signal.status === "SKIPPED" ? "Skipped" : "Skip"}
        </button>
      </div>
      <div className="signal-disclaimer">
        Setup, not a prediction. Option guide is approximate and not backtested.
      </div>
    </div>
  );
}
