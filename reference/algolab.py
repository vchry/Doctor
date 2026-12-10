#!/usr/bin/env python3
"""
algolab.py - free intraday strategy backtester + paper-trade journal (NSE).

Cost: Rs 0. Needs only:  pip install pandas numpy matplotlib yfinance

Workflow
  1) Get data:
       python algolab.py fetch --source yf --symbol ^NSEI --out data/nifty_5m.csv
       (Yahoo gives only ~60 days of 5-min bars -> for more history use Angel One's
        free SmartAPI:  python algolab.py fetch --source angel --symbol NIFTY --days 700 --out data/nifty_5m.csv
        or export a CSV yourself: columns datetime,open,high,low,close,volume)
  2) Backtest:
       python algolab.py backtest --data data/nifty_5m.csv --strategy orb
       python algolab.py backtest --data data/nifty_5m.csv --strategy all
  3) Paper trade (run once after 3:30 pm; logs new trades to paper_journal.csv):
       python algolab.py paper --strategy orb --symbol ^NSEI

Rules baked in (so results stay honest)
  - Entry is at the NEXT bar's open after a signal (no peeking at the signal bar).
  - If stop and target are both touched in one bar, the STOP is assumed first.
  - Gaps through the stop fill at the open, not at the stop.
  - Costs + slippage are charged on every trade (edit --cost-bps for your product).
  - One trade per day max, all positions squared off at 15:15.
  - Results are in R (1R = the risk you took on that trade), plus % return at a fixed risk per trade.
"""
import argparse
import os
import sys
import time as _time
from datetime import time as dtime

import numpy as np
import pandas as pd

ENTRY_CUTOFF = dtime(14, 45)   # no new entries after this
SQUAREOFF = dtime(15, 15)      # force exit at this bar's open
JOURNAL = "paper_journal.csv"


# ----------------------------------------------------------------------------- data
def load_csv(path):
    df = pd.read_csv(path, parse_dates=["datetime"]).set_index("datetime").sort_index()
    if "volume" not in df.columns:
        df["volume"] = 0
    return df[["open", "high", "low", "close", "volume"]]


def fetch_yf(symbol, interval="5m", period="60d"):
    import yfinance as yf
    df = yf.download(symbol, interval=interval, period=period, auto_adjust=False, progress=False)
    if df is None or df.empty:
        sys.exit("Yahoo returned no data. Check the symbol (^NSEI, ^NSEBANK) or your internet.")
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    df = df.rename(columns=str.lower)[["open", "high", "low", "close", "volume"]]
    df.index = df.index.tz_convert("Asia/Kolkata").tz_localize(None)
    df.index.name = "datetime"
    return df


def fetch_angel(symbol, days, interval="FIVE_MINUTE"):
    """Angel One SmartAPI (free). UNTESTED here - needs your own credentials in env vars:
    ANGEL_API_KEY, ANGEL_CLIENT_ID, ANGEL_PIN, ANGEL_TOTP_SECRET.  pip install smartapi-python pyotp"""
    from SmartApi import SmartConnect
    import pyotp
    tokens = {"NIFTY": "99926000", "BANKNIFTY": "99926009"}
    if symbol.upper() not in tokens:
        sys.exit(f"Add the symbol token for {symbol} to `tokens` in fetch_angel().")
    api = SmartConnect(api_key=os.environ["ANGEL_API_KEY"])
    sess = api.generateSession(os.environ["ANGEL_CLIENT_ID"], os.environ["ANGEL_PIN"],
                               pyotp.TOTP(os.environ["ANGEL_TOTP_SECRET"]).now())
    if not sess or not sess.get("status"):
        sys.exit(f"Angel login failed: {sess}")
    end = pd.Timestamp.now(tz="Asia/Kolkata").tz_localize(None).normalize() + pd.Timedelta(hours=15, minutes=30)
    start_all = end - pd.Timedelta(days=days)
    rows, hi = [], end
    while hi > start_all:
        lo = max(start_all, hi - pd.Timedelta(days=90))
        r = api.getCandleData({"exchange": "NSE", "symboltoken": tokens[symbol.upper()], "interval": interval,
                               "fromdate": lo.strftime("%Y-%m-%d 09:15"), "todate": hi.strftime("%Y-%m-%d %H:%M")})
        rows += (r or {}).get("data") or []
        hi = lo - pd.Timedelta(minutes=1)
        _time.sleep(0.5)  # stay under the rate limit
    if not rows:
        sys.exit("No candles returned from Angel One.")
    df = pd.DataFrame(rows, columns=["datetime", "open", "high", "low", "close", "volume"])
    df["datetime"] = pd.to_datetime(df["datetime"]).dt.tz_localize(None)
    return df.drop_duplicates("datetime").set_index("datetime").sort_index()


def setup(df, a):
    """Clean data, add indicators, infer bar size."""
    df = df[~df.index.duplicated()].sort_index().dropna(subset=["open", "high", "low", "close"])
    df = df.between_time("09:15", "15:29").copy()
    bm = int(round(df.index.to_series().diff().dropna().dt.total_seconds().median() / 60))
    a.bar_min = max(bm, 1)
    a.or_bars = max(1, a.or_minutes // a.bar_min)
    a.skip_bars = max(1, 30 // a.bar_min)
    df["ema_f"] = df["close"].ewm(span=a.ema_fast, adjust=False).mean()
    df["ema_s"] = df["close"].ewm(span=a.ema_slow, adjust=False).mean()
    return df


# ------------------------------------------------------------------------ strategies
# Each takes one day's bars and returns None or {"i": bar index to enter at its OPEN, "side": +1/-1, "stop": price}
def strat_orb(d, tt, p):
    """Opening Range Breakout: first close beyond the opening range; stop at the other side."""
    ob = p.or_bars
    if len(d) < ob + 3:
        return None
    hi, lo = d["high"].iloc[:ob].max(), d["low"].iloc[:ob].min()
    c = d["close"].values
    for j in range(ob, len(d) - 1):
        if tt[j] > ENTRY_CUTOFF:
            break
        if c[j] > hi:
            return {"i": j + 1, "side": 1, "stop": lo}
        if c[j] < lo:
            return {"i": j + 1, "side": -1, "stop": hi}
    return None


def strat_failed_orb(d, tt, p):
    """Fakeout reversal: breakout of the opening range that closes back inside within N bars -> fade it."""
    ob = p.or_bars
    if len(d) < ob + 3:
        return None
    hi, lo = d["high"].iloc[:ob].max(), d["low"].iloc[:ob].min()
    c, h, l = d["close"].values, d["high"].values, d["low"].values
    broke, ext, bj = 0, None, None
    for j in range(ob, len(d) - 1):
        if tt[j] > ENTRY_CUTOFF:
            break
        if broke == 0:
            if c[j] > hi:
                broke, ext, bj = 1, h[j], j
            elif c[j] < lo:
                broke, ext, bj = -1, l[j], j
        else:
            ext = max(ext, h[j]) if broke == 1 else min(ext, l[j])
            if broke == 1 and c[j] < hi:
                return {"i": j + 1, "side": -1, "stop": ext}
            if broke == -1 and c[j] > lo:
                return {"i": j + 1, "side": 1, "stop": ext}
            if j - bj >= p.fail_bars:
                return None  # breakout held, no fakeout
    return None


def strat_ema_pullback(d, tt, p):
    """Trend = fast EMA vs slow EMA. Enter when a bar dips to the slow EMA and closes back with the trend."""
    ef, es = d["ema_f"].values, d["ema_s"].values
    h, l, c = d["high"].values, d["low"].values, d["close"].values
    for j in range(p.skip_bars, len(d) - 1):
        if tt[j] > ENTRY_CUTOFF:
            break
        if ef[j] > es[j] and l[j] <= es[j] < c[j]:
            return {"i": j + 1, "side": 1, "stop": l[j]}
        if ef[j] < es[j] and h[j] >= es[j] > c[j]:
            return {"i": j + 1, "side": -1, "stop": h[j]}
    return None


STRATS = {"orb": strat_orb, "failed_orb": strat_failed_orb, "ema_pullback": strat_ema_pullback}


# --------------------------------------------------------------------------- engine
def simulate(d, tt, sig, a):
    j, side = sig["i"], sig["side"]
    o, h, l, c = d["open"].values, d["high"].values, d["low"].values, d["close"].values
    slip = a.slip_bps / 1e4
    entry = o[j] * (1 + side * slip)
    stop = sig["stop"]
    risk = (entry - stop) * side
    if risk <= 0 or risk / entry * 1e4 < a.min_risk_bps:
        return None
    target = entry + side * a.rr * risk
    exit_px, reason, kx = None, "EOD", len(d) - 1
    for k in range(j, len(d)):
        if k > j and tt[k] >= SQUAREOFF:
            exit_px, reason, kx = o[k], "EOD", k
            break
        if side == 1:
            if l[k] <= stop:
                exit_px, reason = (min(stop, o[k]) if k > j else stop), "SL"
            elif h[k] >= target:
                exit_px, reason = target, "TP"
        else:
            if h[k] >= stop:
                exit_px, reason = (max(stop, o[k]) if k > j else stop), "SL"
            elif l[k] <= target:
                exit_px, reason = target, "TP"
        if exit_px is not None:
            kx = k
            break
    if exit_px is None:
        exit_px = c[-1]
    exit_adj = exit_px * (1 - side * slip)
    cost = entry * a.cost_bps / 1e4
    pnl = side * (exit_adj - entry) - cost
    return {"entry_time": d.index[j], "side": "LONG" if side == 1 else "SHORT", "entry": round(entry, 2),
            "stop": round(stop, 2), "target": round(target, 2), "exit_time": d.index[kx],
            "exit": round(exit_adj, 2), "reason": reason, "R": pnl / risk, "net_pct": pnl / entry * 100}


def run_backtest(df, name, a):
    strat, rows = STRATS[name], []
    for day, d in df.groupby(df.index.date):
        tt = d.index.time
        sig = strat(d, tt, a)
        if sig:
            t = simulate(d, tt, sig, a)
            if t:
                t["date"], t["strategy"] = day, name
                rows.append(t)
    return pd.DataFrame(rows)


# -------------------------------------------------------------------------- metrics
def stats(tr, risk_pct):
    R = tr["R"].values
    w, lo = R[R > 0], R[R <= 0]
    gl = -lo.sum()
    eq = np.concatenate([[1.0], np.cumprod(1 + risk_pct / 100 * R)])
    best = streak = 0
    for r in R:
        streak = streak + 1 if r <= 0 else 0
        best = max(best, streak)
    return {"trades": len(R), "win_rate": len(w) / len(R) * 100,
            "avg_win_R": w.mean() if len(w) else 0.0, "avg_loss_R": lo.mean() if len(lo) else 0.0,
            "expectancy_R": R.mean(), "profit_factor": (w.sum() / gl) if gl > 0 else float("inf"),
            "total_R": R.sum(), "return_pct": (eq[-1] - 1) * 100,
            "max_drawdown_pct": (eq / np.maximum.accumulate(eq) - 1).min() * 100, "max_losing_streak": best}


def verdict(s):
    notes = []
    if s["trades"] < 100:
        notes.append(f"only {s['trades']} trades - too few to trust (aim for 100+)")
    if s["expectancy_R"] <= 0:
        notes.append("NO EDGE after costs")
    return "; ".join(notes) or "passes basic checks -> confirm out-of-sample, then paper trade"


def print_stats(label, s):
    print(f"\n== {label} ==")
    print(f"  trades {s['trades']} | win rate {s['win_rate']:.1f}% | avg win {s['avg_win_R']:.2f}R | avg loss {s['avg_loss_R']:.2f}R")
    print(f"  expectancy {s['expectancy_R']:+.3f}R/trade | profit factor {s['profit_factor']:.2f} | total {s['total_R']:+.1f}R")
    print(f"  return {s['return_pct']:+.1f}% | max drawdown {s['max_drawdown_pct']:.1f}% | longest losing streak {s['max_losing_streak']}")
    print(f"  -> {verdict(s)}")


def plot_equity(tr, name, a):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    os.makedirs("out", exist_ok=True)
    plt.figure(figsize=(9, 4))
    plt.plot(pd.to_datetime(tr["date"]), tr["R"].cumsum())
    plt.axhline(0, color="grey", lw=0.8)
    plt.title(f"{name}: cumulative R (net of costs)")
    plt.ylabel("R")
    plt.tight_layout()
    path = f"out/equity_{name}.png"
    plt.savefig(path, dpi=110)
    plt.close()
    tr.to_csv(f"out/trades_{name}.csv", index=False)
    return path


# ------------------------------------------------------------------------- commands
def cmd_fetch(a):
    df = fetch_yf(a.symbol, "5m", a.period) if a.source == "yf" else fetch_angel(a.symbol, a.days)
    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    df.to_csv(a.out)
    print(f"Saved {len(df)} bars ({df.index[0]} -> {df.index[-1]}) to {a.out}")


def cmd_backtest(a):
    df = setup(load_csv(a.data), a)
    print(f"{len(df)} bars, {df.index.normalize().nunique()} days, {a.bar_min}-min candles | "
          f"rr={a.rr} cost={a.cost_bps}bps slip={a.slip_bps}bps risk/trade={a.risk_pct}%")
    names = list(STRATS) if a.strategy == "all" else [a.strategy]
    summary = []
    for n in names:
        tr = run_backtest(df, n, a)
        if tr.empty:
            print(f"\n== {n} == no trades generated")
            continue
        s = stats(tr, a.risk_pct)
        print_stats(f"{n} (all data)", s)
        cut = int(len(tr) * a.split)
        if cut >= 10 and len(tr) - cut >= 10:
            print_stats(f"{n} in-sample (first {a.split:.0%})", stats(tr.iloc[:cut], a.risk_pct))
            print_stats(f"{n} OUT-of-sample (last {1 - a.split:.0%})", stats(tr.iloc[cut:], a.risk_pct))
        print(f"  chart: {plot_equity(tr, n, a)}  trades: out/trades_{n}.csv")
        summary.append((n, s["trades"], s["win_rate"], s["expectancy_R"], s["profit_factor"], s["max_drawdown_pct"]))
    if len(summary) > 1:
        print("\n== comparison ==")
        print(pd.DataFrame(summary, columns=["strategy", "trades", "win%", "exp_R", "PF", "maxDD%"]).round(2).to_string(index=False))
        print("\nCaution: picking the best of several tests inflates results. Trust only what also holds out-of-sample.")


def cmd_paper(a):
    if a.strategy == "all":
        sys.exit("Paper-trade one strategy at a time, e.g. --strategy orb")
    df = setup(fetch_yf(a.symbol, "5m", "30d"), a)
    now = pd.Timestamp.now(tz="Asia/Kolkata")
    done = df[(df.index.normalize() < now.tz_localize(None).normalize()) |
              ((df.index.normalize() == now.tz_localize(None).normalize()) & (now.time() >= dtime(15, 30)))]
    new = run_backtest(done, a.strategy, a)
    old = pd.read_csv(JOURNAL, parse_dates=["entry_time", "exit_time"]) if os.path.exists(JOURNAL) else pd.DataFrame()
    if not new.empty:
        if not old.empty:
            seen = set(zip(old["strategy"], old["entry_time"].astype(str)))
            new = new[[(s, str(t)) not in seen for s, t in zip(new["strategy"], new["entry_time"])]]
        # only journal trades from now on, never rewrite history that was not paper-traded live
        if old.empty and not a.backfill:
            new = new[pd.to_datetime(new["date"]) >= now.tz_localize(None).normalize() - pd.Timedelta(days=1)]
        out = pd.concat([old, new], ignore_index=True)
        out.to_csv(JOURNAL, index=False)
        print(f"Added {len(new)} paper trade(s) to {JOURNAL}")
        old = out
    else:
        print("No completed trades to add.")
    j = old[old["strategy"] == a.strategy] if not old.empty else old
    if len(j):
        print_stats(f"paper journal: {a.strategy}", stats(j, a.risk_pct))
    else:
        print("Journal is empty for this strategy.")


def add_common(p):
    p.add_argument("--strategy", default="orb", choices=list(STRATS) + ["all"])
    p.add_argument("--rr", type=float, default=2.0, help="target = rr x risk")
    p.add_argument("--or-minutes", type=int, default=15, help="opening range length")
    p.add_argument("--fail-bars", type=int, default=3, help="failed_orb: bars to fall back inside")
    p.add_argument("--ema-fast", type=int, default=9)
    p.add_argument("--ema-slow", type=int, default=20)
    p.add_argument("--cost-bps", type=float, default=8.0,
                   help="round-trip brokerage+taxes+charges in bps of price (conservative placeholder - set yours)")
    p.add_argument("--slip-bps", type=float, default=1.0, help="slippage per side in bps")
    p.add_argument("--min-risk-bps", type=float, default=10.0, help="skip trades with a tiny stop")
    p.add_argument("--risk-pct", type=float, default=1.0, help="% of capital risked per trade (for return/drawdown)")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch")
    f.add_argument("--source", choices=["yf", "angel"], default="yf")
    f.add_argument("--symbol", default="^NSEI")
    f.add_argument("--period", default="60d")
    f.add_argument("--days", type=int, default=365)
    f.add_argument("--out", default="data/nifty_5m.csv")
    b = sub.add_parser("backtest")
    b.add_argument("--data", required=True)
    b.add_argument("--split", type=float, default=0.7, help="in-sample share of trades")
    add_common(b)
    p = sub.add_parser("paper")
    p.add_argument("--symbol", default="^NSEI")
    p.add_argument("--backfill", action="store_true", help="also log older trades on first run")
    add_common(p)
    a = ap.parse_args()
    {"fetch": cmd_fetch, "backtest": cmd_backtest, "paper": cmd_paper}[a.cmd](a)


if __name__ == "__main__":
    main()
