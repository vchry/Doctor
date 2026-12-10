import { useEffect, useState } from "react";
import { api } from "./lib/api";
import { connectLiveSocket } from "./lib/ws";
import { playAlertPing, showBrowserNotification } from "./lib/sound";
import type { EngineStatus, SignalCardData } from "./lib/types";
import { StatusBar } from "./components/StatusBar";
import { LivePage } from "./pages/LivePage";
import { HistoryPage } from "./pages/HistoryPage";
import { StrategiesPage } from "./pages/StrategiesPage";
import { BacktestPage } from "./pages/BacktestPage";
import { SettingsPage } from "./pages/SettingsPage";

type Tab = "live" | "history" | "strategies" | "backtest" | "settings";

export function App() {
  const [tab, setTab] = useState<Tab>("live");
  const [status, setStatus] = useState<EngineStatus | null>(null);
  const [cards, setCards] = useState<Record<string, SignalCardData | null>>({
    NIFTY: null,
    BANKNIFTY: null
  });
  const [theme, setTheme] = useState<"dark" | "light">("dark");
  const [notifPerm, setNotifPerm] = useState<NotificationPermission>(
    "Notification" in window ? Notification.permission : "denied"
  );

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
  }, [theme]);

  const refreshAll = async () => {
    try {
      const [st, live] = await Promise.all([api.getStatus(), api.getLiveSignals()]);
      setStatus(st);
      setCards(live.cards);
    } catch {
      // backend may still be starting
    }
  };

  useEffect(() => {
    refreshAll();
    const disconnect = connectLiveSocket((msg) => {
      if (msg.type === "status" && msg.status) {
        setStatus(msg.status);
      } else if (msg.type === "signal_created" && msg.signal) {
        playAlertPing();
        showBrowserNotification(
          `${msg.signal.symbol} ${msg.signal.side} (${msg.signal.timeframe})`,
          `Entry ${msg.signal.entry_trigger} | SL ${msg.signal.stop} | Target ${msg.signal.target}`
        );
        refreshAll();
      } else if (msg.type === "signal_resolved" || msg.type === "signal_triggered") {
        refreshAll();
      }
    });
    const timer = window.setInterval(refreshAll, 30000);
    return () => {
      disconnect();
      window.clearInterval(timer);
    };
  }, []);

  return (
    <div className="app-shell">
      <header className="top-nav">
        <div className="brand-title">SetupScout</div>
        <nav className="nav-links">
          {(["live", "history", "strategies", "backtest", "settings"] as Tab[]).map((t) => (
            <button
              key={t}
              className={`nav-tab ${tab === t ? "active" : ""}`}
              onClick={() => setTab(t)}
            >
              {t.charAt(0).toUpperCase() + t.slice(1)}
            </button>
          ))}
        </nav>
      </header>

      <StatusBar status={status} notifPerm={notifPerm} onNotifPermChange={setNotifPerm} />

      <main className="main-content">
        {tab === "live" && <LivePage cards={cards} onRefresh={refreshAll} />}
        {tab === "history" && <HistoryPage />}
        {tab === "strategies" && <StrategiesPage />}
        {tab === "backtest" && <BacktestPage />}
        {tab === "settings" && <SettingsPage theme={theme} onThemeChange={setTheme} />}
      </main>

      <footer className="disclaimer-footer">
        Setup, not a prediction. Not financial advice. Manual execution only.
      </footer>
    </div>
  );
}
