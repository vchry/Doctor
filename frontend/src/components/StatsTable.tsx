import type { MetricsBlock } from "../lib/types";

interface Props {
  label: string;
  metrics: MetricsBlock;
}

export function StatsTable({ label, metrics }: Props) {
  const winStr = metrics.win_rate !== null ? `${metrics.win_rate.toFixed(1)}%` : "n/a";
  const pfStr = metrics.profit_factor !== null ? metrics.profit_factor.toFixed(2) : "n/a";
  const calmarStr = metrics.calmar_ratio !== null ? metrics.calmar_ratio.toFixed(2) : "n/a";
  const wmStr = metrics.worst_month
    ? `${metrics.worst_month.month} (${metrics.worst_month.total_R >= 0 ? "+" : ""}${metrics.worst_month.total_R.toFixed(1)}R)`
    : "n/a";
  const wo5Str =
    metrics.without_top_5_expectancy_R !== null
      ? `${metrics.without_top_5_expectancy_R >= 0 ? "+" : ""}${metrics.without_top_5_expectancy_R.toFixed(3)}R`
      : "n/a";

  return (
    <div className="panel">
      <div className="panel-header">
        <strong>{label}</strong>
        {metrics.warnings.map((w, idx) => (
          <span key={idx} className="badge badge-warn">
            {w}
          </span>
        ))}
      </div>
      <table className="data-table">
        <thead>
          <tr>
            <th>Trades</th>
            <th>Win Rate</th>
            <th>Expectancy</th>
            <th>Profit Factor</th>
            <th>Total R</th>
            <th>Cost (R)</th>
            <th>Max DD %</th>
            <th>Calmar</th>
            <th>Worst Month</th>
            <th>Ex-Top 5 Exp</th>
          </tr>
        </thead>
        <tbody className="mono">
          <tr>
            <td>{metrics.trades}</td>
            <td>{winStr}</td>
            <td>
              {metrics.expectancy_R >= 0 ? "+" : ""}
              {metrics.expectancy_R.toFixed(3)}R
            </td>
            <td>{pfStr}</td>
            <td>
              {metrics.total_R >= 0 ? "+" : ""}
              {metrics.total_R.toFixed(1)}R
            </td>
            <td>
              {metrics.total_cost_R.toFixed(2)}R ({metrics.avg_cost_R.toFixed(3)}/tr)
            </td>
            <td>{metrics.max_drawdown_pct.toFixed(1)}%</td>
            <td>{calmarStr}</td>
            <td>{wmStr}</td>
            <td>{wo5Str}</td>
          </tr>
        </tbody>
      </table>
    </div>
  );
}
