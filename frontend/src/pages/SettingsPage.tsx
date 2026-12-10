import { useEffect, useState } from "react";
import { api } from "../lib/api";

interface Props {
  theme: "dark" | "light";
  onThemeChange: (t: "dark" | "light") => void;
}

export function SettingsPage({ theme, onThemeChange }: Props) {
  const [costBps, setCostBps] = useState("8");
  const [slipBps, setSlipBps] = useState("1");
  const [riskPct, setRiskPct] = useState("1");
  const [maxDaily, setMaxDaily] = useState("2");
  const [telegramEnabled, setTelegramEnabled] = useState(true);
  const [secretsStatus, setSecretsStatus] = useState<Record<string, boolean>>({});
  const [savedMsg, setSavedMsg] = useState<string | null>(null);

  useEffect(() => {
    api.getConfig().then((res) => {
      const c = res.config;
      setCostBps(String(c.costs.cost_bps_round_trip));
      setSlipBps(String(c.costs.slippage_bps_per_side));
      setRiskPct(String(c.costs.risk_pct_per_trade));
      setMaxDaily(String(c.ranker.max_cards_per_symbol_per_day));
      setTelegramEnabled(Boolean(c.alerts.telegram_enabled));
      setSecretsStatus(res.secrets_status);
    });
  }, []);

  const handleSave = async () => {
    await api.updateConfig({
      costs: {
        cost_bps_round_trip: Number(costBps),
        slippage_bps_per_side: Number(slipBps),
        risk_pct_per_trade: Number(riskPct)
      },
      ranker: {
        max_cards_per_symbol_per_day: Number(maxDaily)
      },
      alerts: {
        telegram_enabled: telegramEnabled
      }
    });
    setSavedMsg("Settings saved to config.yaml and snapshot logged.");
  };

  return (
    <div className="panel">
      <div className="panel-header">
        <strong>Settings &amp; Secrets Status</strong>
        <button
          className="btn"
          onClick={() => onThemeChange(theme === "dark" ? "light" : "dark")}
        >
          Theme: {theme === "dark" ? "Dark" : "Light"}
        </button>
      </div>

      <div className="status-group">
        <span className={`badge ${secretsStatus.angel_configured ? "badge-long" : "badge-warn"}`}>
          Angel One .env: {secretsStatus.angel_configured ? "Configured" : "Not set"}
        </span>
        <span className={`badge ${secretsStatus.telegram_configured ? "badge-long" : "badge-warn"}`}>
          Telegram .env: {secretsStatus.telegram_configured ? "Configured" : "Not set"}
        </span>
      </div>

      <div className="form-grid">
        <label className="field">
          Round-trip cost (bps)
          <input type="number" step="0.5" value={costBps} onChange={(e) => setCostBps(e.target.value)} />
        </label>
        <label className="field">
          Slippage / side (bps)
          <input type="number" step="0.5" value={slipBps} onChange={(e) => setSlipBps(e.target.value)} />
        </label>
        <label className="field">
          Risk per trade (%)
          <input type="number" step="0.25" value={riskPct} onChange={(e) => setRiskPct(e.target.value)} />
        </label>
        <label className="field">
          Max cards / symbol / day
          <input type="number" step="1" value={maxDaily} onChange={(e) => setMaxDaily(e.target.value)} />
        </label>
        <label className="field">
          Telegram alerts
          <select
            value={telegramEnabled ? "true" : "false"}
            onChange={(e) => setTelegramEnabled(e.target.value === "true")}
          >
            <option value="true">Enabled</option>
            <option value="false">Disabled</option>
          </select>
        </label>
        <button className="btn btn-primary" onClick={handleSave}>
          Save Settings
        </button>
      </div>

      {savedMsg && <div className="badge badge-long">{savedMsg}</div>}
    </div>
  );
}
