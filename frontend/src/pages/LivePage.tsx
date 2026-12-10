import { useEffect, useState } from "react";
import { api } from "../lib/api";
import type { CandleBar, SignalCardData } from "../lib/types";
import { CandleChart } from "../components/CandleChart";
import { SignalCard } from "../components/SignalCard";

interface Props {
  cards: Record<string, SignalCardData | null>;
  onRefresh: () => void;
}

const SYMBOLS = ["NIFTY", "BANKNIFTY"];

export function LivePage({ cards, onRefresh }: Props) {
  const [tfBySymbol, setTfBySymbol] = useState<Record<string, string>>({
    NIFTY: "5m",
    BANKNIFTY: "5m"
  });
  const [candlesBySymbol, setCandlesBySymbol] = useState<Record<string, CandleBar[]>>({
    NIFTY: [],
    BANKNIFTY: []
  });

  const loadCandles = async (sym: string, tf: string) => {
    try {
      const res = await api.getCandles(sym, tf);
      setCandlesBySymbol((prev) => ({ ...prev, [sym]: res.candles }));
    } catch {
      // ignore if DB has no candles yet
    }
  };

  useEffect(() => {
    SYMBOLS.forEach((sym) => loadCandles(sym, tfBySymbol[sym]));
  }, [tfBySymbol]);

  const handleAction = async (signalId: number, taken: boolean) => {
    await api.recordManual(signalId, taken);
    onRefresh();
  };

  return (
    <div className="live-grid">
      {SYMBOLS.map((sym) => {
        const bars = candlesBySymbol[sym] || [];
        const latest = bars.length > 0 ? bars[bars.length - 1] : null;
        const card = cards[sym] ?? null;

        return (
          <div key={sym} className="panel">
            <div className="panel-header">
              <div>
                <strong>{sym}</strong>{" "}
                <span className="mono">
                  {latest ? latest.close.toLocaleString("en-IN") : "—"}
                </span>
              </div>
              <div className="tf-toggle">
                {["5m", "15m"].map((tf) => (
                  <button
                    key={tf}
                    className={`tf-btn ${tfBySymbol[sym] === tf ? "active" : ""}`}
                    onClick={() => setTfBySymbol((prev) => ({ ...prev, [sym]: tf }))}
                  >
                    {tf}
                  </button>
                ))}
              </div>
            </div>

            <CandleChart candles={bars} signal={card} />
            <SignalCard symbol={sym} signal={card} onAction={handleAction} />
          </div>
        );
      })}
    </div>
  );
}
