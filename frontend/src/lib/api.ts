import type { BacktestResult, CandleBar, EngineStatus, SignalCardData } from "./types";

async function jsonFetch<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json" },
    ...init
  });
  if (!res.ok) {
    const text = await res.text();
    throw new Error(text || `HTTP ${res.status}`);
  }
  return res.json() as Promise<T>;
}

export const api = {
  getStatus: () => jsonFetch<EngineStatus>("/api/status"),
  getLiveSignals: () =>
    jsonFetch<{ cards: Record<string, SignalCardData | null>; today_count: number }>(
      "/api/signals/live"
    ),
  getHistory: (symbol?: string, strategy?: string) => {
    const q = new URLSearchParams();
    if (symbol) q.set("symbol", symbol);
    if (strategy) q.set("strategy", strategy);
    const qs = q.toString();
    return jsonFetch<{ signals: SignalCardData[] }>(`/api/signals/history${qs ? `?${qs}` : ""}`);
  },
  recordManual: (signalId: number, taken: boolean, userNote = "") =>
    jsonFetch<{ signal: SignalCardData }>(`/api/signals/${signalId}/manual`, {
      method: "POST",
      body: JSON.stringify({ taken, user_note: userNote })
    }),
  getCandles: (symbol: string, interval: string) =>
    jsonFetch<{ symbol: string; interval: string; candles: CandleBar[] }>(
      `/api/candles/${symbol}?interval=${interval}&limit=160`
    ),
  getStrategies: () => jsonFetch<{ strategies: Array<any> }>("/api/strategies"),
  toggleStrategy: (name: string, enabled: boolean) =>
    jsonFetch(`/api/strategies/${name}/toggle`, {
      method: "POST",
      body: JSON.stringify({ enabled })
    }),
  runBacktest: (payload: {
    strategy: string;
    symbol: string;
    timeframe: string;
    cost_bps_round_trip?: number;
    slippage_bps_per_side?: number;
    save?: boolean;
  }) =>
    jsonFetch<BacktestResult>("/api/backtest/run", {
      method: "POST",
      body: JSON.stringify(payload)
    }),
  getConfig: () => jsonFetch<{ config: any; secrets_status: Record<string, boolean> }>("/api/config"),
  updateConfig: (payload: any) =>
    jsonFetch("/api/config", {
      method: "PUT",
      body: JSON.stringify(payload)
    })
};
