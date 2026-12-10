import { useEffect, useRef } from "react";
import { createChart, ColorType, type UTCTimestamp } from "lightweight-charts";
import type { CandleBar, SignalCardData } from "../lib/types";

interface Props {
  candles: CandleBar[];
  signal: SignalCardData | null;
}

export function CandleChart({ candles, signal }: Props) {
  const containerRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;

    const chart = createChart(el, {
      width: el.clientWidth,
      height: 300,
      layout: {
        background: { type: ColorType.Solid, color: "#0d1117" },
        textColor: "#8b949e"
      },
      grid: {
        vertLines: { color: "#1f2630" },
        horzLines: { color: "#1f2630" }
      },
      timeScale: {
        timeVisible: true,
        secondsVisible: false
      }
    });

    const series = chart.addCandlestickSeries({
      upColor: "#2ea043",
      downColor: "#f85149",
      borderVisible: false,
      wickUpColor: "#2ea043",
      wickDownColor: "#f85149"
    });

    if (candles.length > 0) {
      series.setData(
        candles.map((c) => ({
          time: c.time as UTCTimestamp,
          open: c.open,
          high: c.high,
          low: c.low,
          close: c.close
        }))
      );
      chart.timeScale().fitContent();
    }

    if (signal) {
      series.createPriceLine({
        price: signal.entry_trigger,
        color: "#388bfd",
        lineWidth: 2,
        title: "Entry"
      });
      series.createPriceLine({
        price: signal.stop,
        color: "#f85149",
        lineWidth: 2,
        title: "SL"
      });
      series.createPriceLine({
        price: signal.target,
        color: "#2ea043",
        lineWidth: 2,
        title: "Target"
      });
    }

    const handleResize = () => {
      if (containerRef.current) {
        chart.applyOptions({ width: containerRef.current.clientWidth });
      }
    };
    window.addEventListener("resize", handleResize);

    return () => {
      window.removeEventListener("resize", handleResize);
      chart.remove();
    };
  }, [candles, signal]);

  return <div ref={containerRef} className="chart-wrap" />;
}
