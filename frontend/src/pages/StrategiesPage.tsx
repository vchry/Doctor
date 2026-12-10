import { useEffect, useState } from "react";
import { api } from "../lib/api";

function formatOos(run: any): string {
  if (!run || !run.trades) return "No run";
  const wr = run.win_rate != null ? `${run.win_rate}%` : "n/a";
  const pf = run.profit_factor != null ? `${run.profit_factor}` : "n/a";
  const exp = run.expectancy_R >= 0 ? `+${run.expectancy_R}R` : `${run.expectancy_R}R`;
  return `${run.trades} tr | ${wr} | ${exp} | PF ${pf}`;
}

export function StrategiesPage() {
  const [strategies, setStrategies] = useState<any[]>([]);

  const load = async () => {
    const res = await api.getStrategies();
    setStrategies(res.strategies);
  };

  useEffect(() => {
    load();
  }, []);

  const handleToggle = async (name: string, enabled: boolean) => {
    await api.toggleStrategy(name, enabled);
    load();
  };

  return (
    <div className="panel">
      <div className="panel-header">
        <strong>Registered Strategies &amp; Latest OOS Stats</strong>
      </div>
      <table className="data-table">
        <thead>
          <tr>
            <th>Strategy</th>
            <th>Enabled</th>
            <th>Timeframes</th>
            <th>Filter</th>
            <th>NIFTY OOS</th>
            <th>BANKNIFTY OOS</th>
          </tr>
        </thead>
        <tbody>
          {strategies.map((st) => {
            const nRun = st.latest_runs?.NIFTY?.out_of_sample;
            const bRun = st.latest_runs?.BANKNIFTY?.out_of_sample;
            return (
              <tr key={st.name}>
                <td className="mono">{st.name}</td>
                <td>
                  <button
                    className={`btn ${st.enabled ? "btn-long" : ""}`}
                    onClick={() => handleToggle(st.name, !st.enabled)}
                  >
                    {st.enabled ? "Enabled" : "Disabled"}
                  </button>
                </td>
                <td className="mono">{(st.timeframes || []).join(", ")}</td>
                <td>{st.requires_filter || "—"}</td>
                <td className="mono">{formatOos(nRun)}</td>
                <td className="mono">{formatOos(bRun)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
