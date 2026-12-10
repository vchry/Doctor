import { useEffect, useState } from "react";
import { api } from "../lib/api";
import type { SignalCardData } from "../lib/types";

export function HistoryPage() {
  const [signals, setSignals] = useState<SignalCardData[]>([]);
  const [symbol, setSymbol] = useState("");
  const [strategy, setStrategy] = useState("");

  const load = async () => {
    const res = await api.getHistory(symbol || undefined, strategy || undefined);
    setSignals(res.signals);
  };

  useEffect(() => {
    load();
  }, [symbol, strategy]);

  return (
    <div className="panel">
      <div className="panel-header">
        <strong>Signal History &amp; Paper Journal</strong>
        <a className="btn" href="/api/signals/export.csv" download>
          Export CSV
        </a>
      </div>

      <div className="form-grid">
        <label className="field">
          Symbol
          <select value={symbol} onChange={(e) => setSymbol(e.target.value)}>
            <option value="">All</option>
            <option value="NIFTY">NIFTY</option>
            <option value="BANKNIFTY">BANKNIFTY</option>
          </select>
        </label>
        <label className="field">
          Strategy
          <select value={strategy} onChange={(e) => setStrategy(e.target.value)}>
            <option value="">All</option>
            <option value="orb">orb</option>
            <option value="failed_orb">failed_orb</option>
            <option value="ema_pullback">ema_pullback</option>
            <option value="cpr_breakout">cpr_breakout</option>
          </select>
        </label>
      </div>

      <table className="data-table">
        <thead>
          <tr>
            <th>Time (IST)</th>
            <th>Symbol</th>
            <th>TF</th>
            <th>Strategy</th>
            <th>Side</th>
            <th>Trigger</th>
            <th>Score</th>
            <th>Status</th>
            <th>Paper R</th>
            <th>Manual</th>
          </tr>
        </thead>
        <tbody className="mono">
          {signals.map((s) => (
            <tr key={s.id} className={s.hidden_reason ? "row-hidden" : ""}>
              <td>{s.signal_time.replace("T", " ").slice(0, 16)}</td>
              <td>{s.symbol}</td>
              <td>{s.timeframe}</td>
              <td>{s.strategy}</td>
              <td>
                <span className={`badge ${s.side === "LONG" ? "badge-long" : "badge-short"}`}>
                  {s.side === "LONG" ? "▲ LONG" : "▼ SHORT"}
                </span>
              </td>
              <td>{s.entry_trigger}</td>
              <td>{s.score}</td>
              <td>
                {s.status}
                {s.hidden_reason ? ` (${s.hidden_reason})` : ""}
              </td>
              <td>
                {s.paper_trade
                  ? `${s.paper_trade.r_mult >= 0 ? "+" : ""}${s.paper_trade.r_mult.toFixed(2)}R (${s.paper_trade.reason})`
                  : "—"}
              </td>
              <td>{s.manual_trade ? (s.manual_trade.taken ? "Taken" : "Skipped") : "—"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
