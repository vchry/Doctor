# SetupScout

A zero-rupee, laptop-run tool that watches **NIFTY** and **BANKNIFTY** on 5-minute and 15-minute candles, runs custom Python strategies, backtests honestly with costs and in/out-of-sample splits, and shows one quiet setup card when a high-quality setup completes.

> **Disclaimer:** Setup, not a prediction. Not financial advice. This tool never places orders; paper trade first and follow the validation gates in `PROJECT_SPEC.md`.

## Quick Start

1. **Configure secrets** (never commit `.env`):
   ```powershell
   Copy-Item .env.example .env
   # Edit .env with Angel One SmartAPI + Telegram credentials (optional for Yahoo/CSV mode)
   ```

2. **Backfill historical candles**:
   ```powershell
   .\.venv\Scripts\python.exe scripts\backfill.py --symbol ALL --days 60 --source yahoo
   # Or with Angel One SmartAPI:
   .\.venv\Scripts\python.exe scripts\backfill.py --symbol ALL --days 700 --source angel
   ```

3. **Run backtests (IS/OOS + Gate 1 check)**:
   ```powershell
   .\.venv\Scripts\python.exe scripts\run_backtest.py --strategy all --symbol NIFTY --save
   .\.venv\Scripts\python.exe scripts\run_backtest.py --strategy all --symbol BANKNIFTY --save
   ```

4. **Start the app** (backend + frontend):
   ```powershell
   .\start.ps1
   ```
   - Backend API: `http://127.0.0.1:8000` (`/health`, `/docs`)
   - Dashboard: `http://localhost:5173`

5. **Replay a historical day**:
   ```powershell
   .\.venv\Scripts\python.exe scripts\replay_day.py --symbol NIFTY --date 2026-06-02
   ```

## Morning Checklist (09:00 IST)
1. Confirm `.env` has valid Angel One & Telegram credentials.
2. Run `.\start.ps1` before `09:15 IST`.
3. Check the top status bar: `LOGIN: OK`, `DATA: LIVE`, `MARKET OPEN`.
4. Click **Enable Browser Alerts & Sound** once so new setup cards ping and notify.
5. Spot-check the first 09:15–09:20 candle against your broker chart.

## Running Tests
```powershell
.\.venv\Scripts\pytest.exe backend\tests
```
