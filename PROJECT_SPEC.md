# SetupScout: Nifty and Bank Nifty "Best Setup of the Day" Tool

A zero-rupee, laptop-run tool that watches Nifty and Bank Nifty live, runs custom strategies on 5-minute and 15-minute candles, and shows **one quiet card** when a high-quality setup completes: side, entry, stop-loss, target and trailing rule. It also backtests strategies on history and keeps an automatic paper-trade journal of every signal.

The user places trades **manually** (paper first, in the FrontPage app; real money only after the validation gates in section 14). This tool never places orders.

> This is a research and decision-support tool. It does not predict the market and is not financial advice. Most intraday traders lose money; the tool exists to find out cheaply and honestly whether a strategy has an edge.

---

## 1. Goals and non-goals

### Goals
1. Get live 5m and 15m candles for Nifty and Bank Nifty for Rs 0.
2. Let the user drop in custom strategies as small Python files.
3. Backtest any strategy on history with realistic costs, and show out-of-sample results.
4. During market hours, show **only** completed setups, ranked, with exact entry, stop-loss, target and trailing rule.
5. Auto-log every signal and its outcome, whether or not the user took it.
6. Alert via a browser sound/notification and a free Telegram message.

### Non-goals (do not build)
- No order placement, no broker trading login, no auto-trading.
- No per-second or tick-by-tick signals.
- No paid data, paid hosting, or paid APIs.
- No integration with FrontPage (it is entered by hand).
- No "guaranteed profit" language anywhere in the UI.

---

## 2. Principles the code must follow

1. **No look-ahead.** A signal uses only candles that have fully closed. Entry is the next candle's open (or a stop-trigger level), never the signal candle's own price.
2. **Pessimistic fills.** If stop and target are both touched inside one candle, assume the stop hit first. A gap through the stop fills at the open, not at the stop.
3. **Costs always on.** Brokerage, taxes, charges and slippage are applied to every simulated trade. Defaults are conservative placeholders; the user sets real values in config.
4. **One code path.** The same strategy file and the same `simulate()` trade logic power backtest, replay, and live paper tracking, so results cannot drift apart.
5. **Honest statistics.** Always show trade count, out-of-sample results, and a warning when the sample is small (under 100 trades) or when many strategies were tested and the best was picked.
6. **Quiet by default.** No signal is a valid output. Cap cards per index per day.
7. **Secrets stay local.** API keys and TOTP secret live in `.env`, never in code, logs, or git.

---

## 3. Architecture

```
 Angel One SmartAPI (free)            Fyers API (fallback)         CSV import
        |                                   |                          |
        +--------------+--------------------+--------------------------+
                       v
              [ Data layer: provider adapters ]
                       v
              [ Candle store (SQLite) ]  <---- historical backfill
                       v
   +-------------------+--------------------------+
   |                                              |
[ Backtest engine ]                       [ Live engine (scheduler) ]
 strategies + simulate()                   on every 5m / 15m candle close:
 metrics, in/out-of-sample                 run strategies -> signals
   |                                              |
   v                                              v
[ Strategy stats ] -----------------> [ Ranker: best setup of the day ]
                                                  |
                          +-----------------------+---------------------+
                          v                       v                     v
                   [ Signal tracker ]     [ Dashboard (React) ]   [ Telegram alert ]
                   (paper outcomes)       cards + history + stats
```

### Tech stack (all free)

| Layer | Choice | Why |
|---|---|---|
| Backend | Python 3.11+, FastAPI, uvicorn | pandas for candles and backtests; Angel One's official SDK is Python |
| Data | pandas, numpy | candle math |
| Database | SQLite (single file `data/setupscout.db`) via SQLAlchemy | zero setup, runs on the laptop; can swap to Postgres later |
| Scheduler | APScheduler (or a simple asyncio loop) | fire at candle closes, IST timezone |
| Live push | FastAPI WebSocket (native) | server to browser |
| Frontend | React + TypeScript + Vite | user's usual stack |
| Charts | TradingView Lightweight Charts (free, open source) | candlesticks with entry/SL/target lines |
| Styling | **External CSS files** (no injected style tags) | user preference |
| Alerts | Telegram Bot API (free) + browser Notification API + audio | phone and laptop |
| Tests | pytest | engine correctness |
| Config | `.env` + `config.yaml` | secrets vs settings |

### Folder structure

```
setupscout/
  PROJECT_SPEC.md
  .env.example
  .gitignore
  config.yaml
  backend/
    pyproject.toml
    app/
      main.py                  # FastAPI app, routes, websocket
      settings.py              # loads .env + config.yaml
      db.py                    # SQLAlchemy engine + models
      data/
        base.py                # CandleProvider interface
        angel_one.py           # primary provider
        fyers.py               # fallback provider
        csv_provider.py        # import/export
        yahoo.py               # quick-start, delayed, ~60d of 5m only
        store.py               # read/write candles, gap detection
        calendar.py            # NSE session times, holiday handling
      strategies/
        base.py                # Strategy ABC + Signal dataclass
        orb.py
        failed_orb.py
        ema_pullback.py
        cpr_pivot.py           # later
        registry.py            # auto-discovers strategy files
      engine/
        simulate.py            # trade simulation (single source of truth)
        costs.py               # cost model
        metrics.py             # R, expectancy, PF, drawdown, streaks
        backtest.py            # runs strategies over history, in/out-of-sample split
        live.py                # candle-close loop, signal lifecycle
        ranker.py              # picks the best setup of the day
        options.py             # index level -> option suggestion
      alerts/
        telegram.py
      api/
        routes_signals.py
        routes_backtest.py
        routes_stats.py
        routes_config.py
    tests/
  frontend/
    package.json
    src/
      main.tsx
      pages/ (Live, History, Strategies, Backtest, Settings)
      components/ (SignalCard, CandleChart, StatsTable, StatusBar)
      styles/ (base.css, card.css, chart.css, layout.css, theme.css)
      lib/ (ws.ts, api.ts, types.ts, sound.ts)
  scripts/
    backfill.py
    run_backtest.py
    replay_day.py              # replays a past day as if live
  reference/
    algolab.py                 # existing single-file backtester (see section 15)
```

---

## 4. Data layer

### 4.1 Provider interface

```python
class CandleProvider(Protocol):
    def login(self) -> None: ...
    def get_candles(self, symbol: str, interval: str, start: datetime, end: datetime) -> pd.DataFrame: ...
    def latest_closed_candle(self, symbol: str, interval: str) -> Candle: ...
    def stream_ltp(self, symbols: list[str], on_tick: Callable) -> None: ...   # optional, later
```

Candle DataFrame columns: `datetime` (IST, tz-naive, candle START time), `open, high, low, close, volume`.

### 4.2 Primary provider: Angel One SmartAPI (free)
- Requires a free Angel One account (used only for data; the user's trading broker can stay Groww).
- Official Python SDK: `smartapi-python` (+ `pyotp` for the TOTP code).
- Credentials in `.env`: `ANGEL_API_KEY`, `ANGEL_CLIENT_ID`, `ANGEL_PIN`, `ANGEL_TOTP_SECRET`.
- Login once each morning before 9:15. Tokens expire daily; re-login automatically when a call fails with an auth error.
- Index tokens (verify against Angel's instrument master file before trusting): NIFTY `99926000`, BANKNIFTY `99926009`, exchange `NSE`.
- Historical candles: intervals `FIVE_MINUTE`, `FIFTEEN_MINUTE` (and `ONE_MINUTE`). The API limits how many days one request may span; fetch in chunks (start with 90 days for 5m and lower it if the API rejects it).
- Documented rate limits (verify at build time): about 1 market-data request per second, 3 historical-candle requests per second. Sleep between calls, retry with exponential backoff.
- The index has no real volume. Anything volume-based (VWAP) must use the **near-month futures** contract instead; add a `futures_symbol` mapping later.
- Historical data is documented for NSE equity and futures; **option-contract history may not be available**. Do not depend on it.

### 4.3 Fallback provider: Fyers
- Free API with market and historical data. Implement behind the same interface after Angel One works.

### 4.4 Quick-start provider: Yahoo (yfinance)
- Symbols `^NSEI`, `^NSEBANK`. About 60 days of 5m bars, possibly delayed. Good for smoke tests, **not** for live signals or serious backtests.

### 4.5 Live candle strategy (v1, simple)
- Do not build candles from ticks in v1.
- At each 5m candle close (09:20, 09:25, ... 15:30), wait 3 to 5 seconds, then fetch the just-closed candle(s) via the historical endpoint. Build the 15m candle by aggregating three 5m candles (or fetch it directly and compare).
- If the latest candle is missing or stale, retry for up to 30 seconds, then mark the data status as `STALE` in the UI and **suppress signals** until fresh.
- Tick streaming via WebSocket is a later optimization, used only to display the live price and to watch whether an entry level has been reached.

### 4.6 Candle store rules
- Table `candles(symbol, interval, ts, open, high, low, close, volume)` with a unique key on `(symbol, interval, ts)`.
- Only store fully closed candles. Never store a partial candle as final.
- Keep only 09:15 to 15:30 session candles. Detect and log gaps; refill from the provider.
- Timezone: treat everything as IST. Convert any UTC-aware data to IST then drop the tz.
- Holidays and special sessions (e.g. Muhurat): load from a config list; the live engine idles on non-trading days.

---

## 5. Strategy plug-in layer

### 5.1 The contract

```python
@dataclass
class Signal:
    strategy: str
    symbol: str                 # NIFTY | BANKNIFTY
    timeframe: str              # "5m" | "15m"
    side: Literal["LONG", "SHORT"]
    signal_time: datetime       # close time of the candle that produced it
    entry_trigger: float        # price level; entry is valid only at/after this
    entry_mode: Literal["NEXT_OPEN", "STOP_ABOVE", "STOP_BELOW"]
    stop: float
    rr_target: float            # target = entry +/- rr_target * risk
    trail: TrailRule | None     # e.g. move stop to breakeven at +1R, then trail by N bars
    valid_until: datetime       # skip the trade if not triggered by then
    max_slippage_pts: float     # skip if price already ran this far past entry
    notes: str                  # human-readable reason, shown on the card

class Strategy(ABC):
    name: str
    timeframes: list[str]       # which candle sizes it needs
    params: dict                # defaults, overridable from config

    @abstractmethod
    def on_candle_close(self, ctx: StrategyContext) -> Signal | None: ...
```

`StrategyContext` gives: the current day's candles for each requested timeframe, the previous N days, derived series (EMAs, ATR, previous-day high/low/close, CPR levels), and the clock. It must make future candles **impossible to access** (slice at the closed candle).

### 5.2 Rules for strategy authors
- Pure function of the context. No network, no files, no globals.
- Return `None` most of the time.
- One signal per strategy per symbol per day by default (configurable).
- No new entries after 14:45; every position is squared off at 15:15.

### 5.3 Strategies to ship first
1. **ORB** (opening range breakout): range of the first 15 minutes (configurable); first close beyond the range triggers; stop at the opposite side; target `rr`.
2. **Failed ORB** (fakeout reversal): breakout that closes back inside the range within N bars is faded; stop beyond the false-breakout extreme.
3. **EMA pullback**: trend by 9 vs 20 EMA; a bar dips to the slow EMA and closes back with the trend; stop beyond that bar.
4. **CPR and pivots** (phase 2): narrow CPR favors breakout days, wide CPR favors range days; use as a **day-type filter** for the strategies above.
5. **VWAP pullback** (phase 2): needs futures volume.

### 5.3a Combining strategies
- **Filters**: a strategy may declare `requires_filter = "narrow_cpr"`. A filter is just a boolean function of the day context.
- **Confluence**: when two or more strategies signal the same side on the same symbol within a short window, the ranker adds a confluence bonus.
- Combined "mixed" strategies are simply new files that call other strategies' logic.

### 5.4 Registry
Any file in `strategies/` exposing a `Strategy` subclass is auto-discovered. Enabling/disabling and parameters live in `config.yaml`.

---

## 6. Backtest engine

### 6.1 Trade simulation (single source of truth: `engine/simulate.py`)
- Entry at the next candle's open (or at the stop-trigger level if the price reaches it), plus adverse slippage.
- Stop and target checked candle by candle; **stop wins ties**; gap-through fills at the open.
- Trailing rule applied candle by candle using only prior closed candles.
- Forced exit at 15:15 at that candle's open.
- Skip trades whose stop is tiny (configurable `min_risk_bps`, default 10) to avoid absurd R values.
- Output per trade: entry/exit time and price, side, stop, target, exit reason (`SL`, `TP`, `TRAIL`, `EOD`), net R, net percent.

### 6.2 Costs (`engine/costs.py`)
- Config `cost_bps_round_trip` (default 8, a conservative placeholder) and `slippage_bps_per_side` (default 1).
- The user must verify current brokerage, STT, exchange and GST charges for futures or options and update the config. Do not hardcode tax rates in code; keep them in config with a "last verified" date.

### 6.3 Metrics (`engine/metrics.py`)
Trades, win rate, average win/loss in R, expectancy (R per trade), profit factor, total R, return at fixed risk per trade (default 1%), max drawdown, longest losing streak.

### 6.4 Validation features (required)
- **In-sample / out-of-sample split** (default 70/30 by time). Always display both.
- **Walk-forward** (phase 2): rolling train/test windows.
- **Parameter sweep guard**: if a sweep is run, show the full table and warn that the best row is likely overfit; require it to hold out-of-sample.
- **Sample-size warning** under 100 trades.
- **Multiple-testing warning** when comparing several strategies.
- **Random-walk sanity test** (automated test): on pure random data every strategy must show no edge after costs. If one does, there is a look-ahead bug.

### 6.5 Outputs
- Console/CSV report, equity-curve chart, trades CSV, and a stored `backtest_runs` row so results appear in the dashboard.

---

## 7. Ranking: "best setup of the day"

For each new signal compute a score from:

| Input | Meaning |
|---|---|
| Strategy quality | out-of-sample expectancy and profit factor from the latest stored backtest for that strategy and symbol |
| Confluence | number of other strategies agreeing on the same side |
| Reward-to-risk | target distance versus stop distance |
| Day-type fit | e.g. breakout strategy on a narrow-CPR day |
| Time of day | penalty for late-day entries |

Rules:
- Show at most **1 card per symbol** at a time and at most **2 per symbol per day** (configurable).
- Hide any signal from a strategy whose latest out-of-sample expectancy is not positive (show it greyed in History only).
- A card shows the strategy's historical win rate, expectancy and trade count, plus a clear label such as "setup, not a prediction".

---

## 8. Option suggestion (approximate)

Signals and backtests run on the **index**. The card also suggests an option trade as a guide only:
- Direction: LONG signal -> buy ATM or one-step ITM Call; SHORT -> Put (config).
- Strike: nearest to the index trigger, using the strike step from the instrument master.
- Expiry: read from the instrument master (nearest weekly/monthly as configured). **Do not hardcode expiry weekdays or lot sizes**; they change over time. Load them from Angel One's instrument master and refresh it daily.
- Premium stop-loss estimate: `premium_SL ~ premium_now - delta * index_risk_points` with delta about 0.5 for ATM (configurable). Label it **approximate**.
- Show the live option LTP (from the free feed) so the user can check the real premium before entering. Warn that spreads and slippage in options are larger than on the index.
- Never present the option numbers as backtested.

---

## 9. Live engine

### 9.1 Loop
1. 09:00: refresh instrument master, log in, backfill any missing candles, load config, health check.
2. 09:15 to 15:30: at each 5m close (and 15m close), fetch candles, run all enabled strategies, collect signals.
3. Send signals to the ranker; emit the winner(s) over WebSocket, Telegram and the sound alert.
4. Track each emitted signal through its lifecycle with every new candle.
5. 15:30: square off any open tracked signal at the 15:15 rule, write the daily summary, store everything.

### 9.2 Signal lifecycle (state machine)
`NEW -> WAITING_TRIGGER -> ACTIVE -> (HIT_TARGET | HIT_STOP | TRAILED_OUT | EOD_EXIT)` or `EXPIRED` (not triggered by `valid_until`) or `SKIPPED` (ran too far past entry).

Outcome simulation reuses `simulate()` so live paper results match backtest logic.

### 9.3 Safety behaviors
- Stale data -> status banner and **no new signals**.
- Login or API failure -> retry with backoff, show red status, send one Telegram alert, never spam.
- Duplicate protection: a strategy cannot emit the same signal twice (unique key `strategy, symbol, signal_time`).
- Restart safe: on startup reload today's candles and open signal states from the database and continue.
- Clock: use IST; never trust the laptop's timezone setting.
- Laptop sleep warning: show a banner if no candle has been processed in more than 10 minutes during market hours.

### 9.4 Replay mode (for testing)
`scripts/replay_day.py` feeds a historical day into the live engine candle by candle at accelerated speed, so the whole pipeline (signals, ranking, cards, alerts, tracking) can be tested without waiting for the market.

---

## 10. Dashboard (React + TypeScript, external CSS)

### 10.1 Live page (the main screen)
- Top status bar: market open/closed, data status (LIVE / STALE), last candle time, login status, next candle countdown.
- Two columns: NIFTY and BANKNIFTY. Each shows the live price, a candlestick chart (5m/15m toggle) and the current best setup card or "No setup right now".
- Chart overlays: entry, stop, target as horizontal lines; a marker at the signal candle.

### 10.2 Signal card (exact content)
```
BANKNIFTY . LONG . 15m                          score 78
Enter above   52,340    (valid until 10:45, skip if above 52,365)
Stop-loss     52,260    (-80 pts)
Target        52,500    (+160 pts, 2R)
Trail         move SL to entry at +1R, then trail 2 candles
Why           ORB + EMA pullback agree; narrow CPR day
History       ORB: 54 trades OOS, win 44%, expectancy +0.18R   [small sample]
Option guide  BANKNIFTY <strike> CE ~ premium 310, approx SL 270 (approximate)
[ I took this trade ]  [ Skip ]
```

### 10.3 Other pages
- **History**: every signal ever shown with outcome, R, strategy, taken/not taken; filters.
- **Strategies**: per strategy and symbol backtest stats, out-of-sample vs in-sample, equity curve, enable/disable toggle, parameters.
- **Backtest**: pick strategy, symbol, date range, parameters, costs; run and view report.
- **Settings**: costs, risk per trade, caps, Telegram token, alert sound, theme.

### 10.4 UI rules
- All styling in external CSS files under `src/styles/`; no inline style tags injected from components.
- Dark theme default; large readable card; color is never the only signal for long/short (also text/icon).
- Browser Notification API plus an audio ping on a new card; the user must click once to grant permission.
- Disclaimer footer on every page: "Setup, not a prediction. Not financial advice."

---

## 11. Alerts

### Telegram (free)
- User creates a bot with BotFather and puts `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` in `.env`.
- Message mirrors the card text. One message per new card, one when a tracked signal resolves, one daily summary, one for outages.
- Rate limit: at most one outage message per 15 minutes.

---

## 12. Database schema (SQLite)

| Table | Key columns |
|---|---|
| `candles` | symbol, interval, ts, o, h, l, c, v (unique on symbol, interval, ts) |
| `signals` | id, strategy, symbol, timeframe, side, signal_time, entry_trigger, stop, target, trail_json, valid_until, score, notes, status |
| `signal_events` | signal_id, ts, event (TRIGGERED, STOP, TARGET, TRAIL, EOD, EXPIRED, SKIPPED), price |
| `paper_trades` | signal_id, entry_time, entry, exit_time, exit, reason, R, net_pct (auto-simulated for every signal) |
| `manual_trades` | signal_id, taken (bool), user_entry, user_exit, user_note (the "I took this" button) |
| `backtest_runs` | id, strategy, symbol, params_json, start, end, costs_json, in_sample_stats, oos_stats, created_at |
| `config_snapshots` | ts, config_json (so every result is reproducible) |

---

## 13. Testing plan

1. **Unit tests** for `simulate()`: stop-first tie rule, gap-through-stop fill, EOD exit, slippage and costs applied, trailing rules.
2. **Look-ahead test**: feed a strategy only candles up to t and confirm the signal never changes when later candles are appended.
3. **Random-walk test**: generated data with no drift must produce non-positive expectancy after costs for every strategy.
4. **Provider tests** with recorded fixtures (no live network in CI).
5. **Replay test**: replaying a stored day yields the same signals as the batch backtest for that day.
6. **Idempotency test**: running the live loop twice on the same candle emits one signal.
7. **Manual smoke test** each morning for the first week: compare candles in the tool against the Angel One app chart.

---

## 14. Validation gates (before any real money)

**Gate 1, backtest** (per strategy and symbol, on 2+ years of 5m data if obtainable):
- 100+ trades overall.
- Positive expectancy after costs on **both** in-sample and out-of-sample.
- Profit factor above about 1.3 out-of-sample, max drawdown tolerable to the user.
- Result not dependent on one narrow parameter value (neighbors also work).

**Gate 2, paper trading** (3 to 4 weeks minimum):
- Purpose: confirm live fills, timing and costs match the backtest, and that the tool runs reliably. It cannot prove profitability on its own (about 20 trades a month is a small sample).
- Compare auto-logged signal results with the user's manual FrontPage results; investigate large differences.

**Gate 3, small real capital**:
- Risk per trade at most 0.5 to 1% of the capital set aside.
- Hard daily loss limit and weekly loss limit; stop trading for the day when hit.
- Run for months (the user's 6-month plan) to accumulate 100+ live trades.
- Stop and re-evaluate if live results fall well below the backtest range.

---

## 15. Existing asset

`reference/algolab.py` (provided earlier) is a working single-file backtester: ORB, failed-ORB and EMA-pullback strategies, cost and slippage model, in/out-of-sample split, R-based metrics, and a paper journal. Use it as the **reference implementation** when porting logic into `engine/` and `strategies/`. It was tested on synthetic data only (the fetch commands for Yahoo and Angel One were not tested against live services).

---

## 16. Build phases (step by step)

Work one phase at a time. Finish, test, and commit each phase before starting the next. After each phase, stop and report what was built, what was tested, and what is unverified.

### Phase 0: Scaffold
- Create the folder structure, `pyproject.toml`, Vite React TS app, `.env.example`, `.gitignore` (must ignore `.env`, `data/`, `out/`), `config.yaml`, README.
- **Done when:** backend starts and `/health` returns OK; frontend loads a blank page.

### Phase 1: Data layer
- `CandleProvider` interface, CSV provider, Yahoo provider, Angel One provider (login with TOTP, historical candles in chunks, rate limiting, retries), candle store, calendar.
- `scripts/backfill.py --symbol NIFTY --days 700`.
- **Done when:** the user's candles for Nifty and Bank Nifty are in SQLite with no unexplained gaps, and a spot-check against the Angel One chart matches.

### Phase 2: Engine core and strategies
- `simulate.py`, `costs.py`, `metrics.py`, strategy base and registry, then ORB, failed ORB, EMA pullback.
- Tests 1 to 3 from section 13 must pass.
- **Done when:** `scripts/run_backtest.py --strategy all --symbol NIFTY` prints in-sample and out-of-sample reports.

### Phase 3: Research report
- Run all strategies on Nifty and Bank Nifty; save to `backtest_runs`; produce a short written summary of which (if any) pass Gate 1. Add CPR as a filter and re-test.
- **Done when:** a results table exists and the user decides which strategies are allowed to go live.

### Phase 4: Live engine (no UI yet)
- Candle-close scheduler, fetch-and-store loop, strategy runner, signal lifecycle, signal tracker, replay script, restart safety, stale-data handling.
- **Done when:** `replay_day.py` on a past day produces the same signals as the batch backtest, and a live dry run during market hours logs signals to the console and database.

### Phase 5: Ranker and option guide
- Scoring, caps per day, out-of-sample filter, option suggestion with instrument master.
- **Done when:** unit tests cover scoring and caps; sample cards print correctly in the console.

### Phase 6: Dashboard
- FastAPI routes and WebSocket; React pages Live, History, Strategies, Backtest, Settings; chart overlays; "I took this" button; external CSS only.
- **Done when:** replay mode drives the Live page end to end with cards, chart lines, sound and notification.

### Phase 7: Alerts and journal
- Telegram integration, daily summary, outage alerts, journal exports (CSV).
- **Done when:** a replayed day sends the expected Telegram messages exactly once each.

### Phase 8: Hardening
- Login retry/refresh, laptop-sleep banner, config validation, logging without secrets, a one-command start script, and a README with morning checklist.
- **Done when:** the app survives a forced restart mid-session and a simulated API outage without duplicate or lost signals.

### Phase 9: Paper-trading protocol
- Run live for 3 to 4 weeks following Gate 2; weekly review of auto-logged vs manual results; adjust only through documented, tested changes.

### Phase 10 (optional, later)
- Fyers fallback provider, tick streaming for the live price, walk-forward testing, VWAP with futures volume, more strategies.

---

## 17. Working rules for the coding agent

1. **Output complete files**, not partial diffs or "rest unchanged" fragments, whenever you create or modify a file.
2. **All CSS in external `.css` files**; do not inject style tags from components.
3. Work one phase at a time. At the end of each phase list: files changed, tests run and their results, anything unverified.
4. Ask before changing the architecture, adding a paid service, or adding any order-placement feature (not allowed).
5. Never write secrets into code, logs, test fixtures or git. Use `.env`.
6. Do not claim an API behaves a certain way without checking the current official docs or testing it; mark unverified assumptions clearly.
7. Never weaken a correctness rule (no look-ahead, stop-first, costs on) to make a backtest look better.
8. Prefer simple and readable over clever. Add tests with every engine change.
9. Keep UI copy honest: "setup, not a prediction", no guarantees.

---

## 18. Facts to verify at build time

These were gathered from public pages and may change; check the official docs before relying on them:
- Angel One SmartAPI: free access, free historical data, exact interval names, maximum days per historical request, rate limits, whether option-contract history exists, index symbol tokens.
- Fyers free data limits and login flow.
- Current NSE charges for the chosen instrument (brokerage, STT, exchange, GST, stamp duty) and slippage on index options.
- Current lot sizes, strike steps and expiry days for Nifty and Bank Nifty (load from the instrument master, never hardcode).
- Yahoo intraday history limit and delay.
- NSE holiday list for the year.

---

## 19. How to use this file with a coding agent

1. Create an empty project folder, put this file at the root as `PROJECT_SPEC.md`, and copy `algolab.py` into `reference/`.
2. **Claude Code or Claude Desktop (code mode)**: open the folder. For Claude Code, also save a copy as `CLAUDE.md` so it is loaded automatically in every session.
3. **Google Antigravity**: open the folder as the workspace and use this file as the first prompt/reference; check Antigravity's own docs for where its persistent rules file lives and put sections 2 and 17 there.
4. Start with this prompt:
   > Read PROJECT_SPEC.md fully. Do Phase 0 only. Follow section 17. When finished, summarize what you built, how you tested it, and what is unverified. Do not start Phase 1.
5. After each phase, review the summary, run the tests yourself, then send:
   > Phase N is accepted. Read PROJECT_SPEC.md again and do Phase N+1 only.
6. If something breaks, paste the exact error and ask the agent to fix it without changing earlier accepted phases.

---

## 20. Open decisions for the user

- Primary data provider: Angel One (recommended) or Fyers first.
- Instrument to trade by hand: index options, futures, or both (affects the card's option guidance).
- Risk per trade and daily loss limit for the future real-money stage.
- Which strategies to include beyond the first three.
- Whether to run the 5-minute only, 15-minute only, or both timeframes at launch.
