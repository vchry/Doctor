import { useState } from "react";
import { api } from "../lib/api";
import type { BacktestResult } from "../lib/types";
import { StatsTable } from "../components/StatsTable";

export function BacktestPage() {
  const [strategy, setStrategy] = useState("orb");
  const [symbol, setSymbol] = useState("NIFTY");
  const [timeframe, setTimeframe] = useState("5m");
  const [costBps, setCostBps] = useState("8");
  const [slipBps, setSlipBps] = useState("1");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<BacktestResult | null>(null);

  const handleRun = async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await api.runBacktest({
        strategy,
        symbol,
        timeframe,
        cost_bps_round_trip: Number(costBps),
        slippage_bps_per_side: Number(slipBps),
        save: true
      });
      setResult(res);
    } catch (e: any) {
      setError(e?.message ?? "Backtest failed");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="panel">
      <div className="panel-header">
        <strong>Backtest Runner (Scorecard, IS / OOS Split, Costs Always On)</strong>
      </div>

      <div className="form-grid">
        <label className="field">
          Strategy
          <select value={strategy} onChange={(e) => setStrategy(e.target.value)}>
            <option value="orb">orb</option>
            <option value="failed_orb">failed_orb</option>
            <option value="ema_pullback">ema_pullback</option>
            <option value="cpr_breakout">cpr_breakout</option>
          </select>
        </label>
        <label className="field">
          Symbol
          <select value={symbol} onChange={(e) => setSymbol(e.target.value)}>
            <option value="NIFTY">NIFTY</option>
            <option value="BANKNIFTY">BANKNIFTY</option>
          </select>
        </label>
        <label className="field">
          Timeframe
          <select value={timeframe} onChange={(e) => setTimeframe(e.target.value)}>
            <option value="5m">5m</option>
            <option value="15m">15m</option>
          </select>
        </label>
        <label className="field">
          Round-trip cost (bps)
          <input value={costBps} onChange={(e) => setCostBps(e.target.value)} type="number" step="0.5" />
        </label>
        <label className="field">
          Slippage / side (bps)
          <input value={slipBps} onChange={(e) => setSlipBps(e.target.value)} type="number" step="0.5" />
        </label>
        <button className="btn btn-primary" onClick={handleRun} disabled={loading}>
          {loading ? "Running..." : "Run Backtest"}
        </button>
      </div>

      {error && <div className="badge badge-short">{error}</div>}

      {result && (
        <>
          <div className="panel-header">
            <span>
              Scorecard:{" "}
              <span className={`badge ${result.scorecard?.passed ? "badge-long" : "badge-warn"}`}>
                {result.scorecard?.passed ? "PASS" : "FAIL"}
              </span>
            </span>
          </div>

          <StatsTable label="All Trades" metrics={result.all} />
          <StatsTable label="Oldest Period (40%)" metrics={result.oldest} />
          <StatsTable label="Middle Period (30%)" metrics={result.middle} />
          <StatsTable label="Vault / OOS Period (30%)" metrics={result.vault} />
          <StatsTable
            label="With Fixed Rules (max 2/day, stop after -2R)"
            metrics={result.rules_comparison.with_daily_rules}
          />

          {result.all.yearly.length > 0 && (
            <div className="panel">
              <div className="panel-header">
                <strong>Yearly Results</strong>
              </div>
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Year</th>
                    <th>Trades</th>
                    <th>Total R</th>
                    <th>Expectancy</th>
                    <th>Return %</th>
                    <th>Profitable</th>
                  </tr>
                </thead>
                <tbody className="mono">
                  {result.all.yearly.map((y) => (
                    <tr key={y.year}>
                      <td>{y.year}</td>
                      <td>{y.trades}</td>
                      <td>
                        {y.total_R >= 0 ? "+" : ""}
                        {y.total_R.toFixed(1)}R
                      </td>
                      <td>
                        {y.expectancy_R >= 0 ? "+" : ""}
                        {y.expectancy_R.toFixed(3)}R
                      </td>
                      <td>
                        {y.return_pct >= 0 ? "+" : ""}
                        {y.return_pct.toFixed(1)}%
                      </td>
                      <td>{y.profitable ? "Yes" : "No"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {result.trades.length > 0 && (
            <div className="panel">
              <div className="panel-header">
                <strong>Simulated Trades ({result.trades.length})</strong>
              </div>
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Entry Time</th>
                    <th>Side</th>
                    <th>Entry</th>
                    <th>Exit</th>
                    <th>Reason</th>
                    <th>Net R</th>
                    <th>Cost (R)</th>
                  </tr>
                </thead>
                <tbody className="mono">
                  {result.trades.slice(-30).reverse().map((t, idx) => (
                    <tr key={idx}>
                      <td>{t.entry_time.replace("T", " ").slice(0, 16)}</td>
                      <td>{t.side}</td>
                      <td>{t.entry}</td>
                      <td>{t.exit}</td>
                      <td>{t.reason}</td>
                      <td>
                        {t.r_mult >= 0 ? "+" : ""}
                        {t.r_mult.toFixed(2)}R
                      </td>
                      <td>{t.cost_r.toFixed(3)}R</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
    </div>
  );
}
