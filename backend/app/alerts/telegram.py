"""Free Telegram Bot API alerts with outage rate-limiting (never logs secrets)."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any

import httpx

from ..settings import Settings, get_settings

logger = logging.getLogger(__name__)


class TelegramNotifier:
    def __init__(self, settings: Settings | None = None):
        self.settings = settings or get_settings()
        self._last_outage_sent: datetime | None = None

    @property
    def is_ready(self) -> bool:
        sec = self.settings.secrets
        return (
            self.settings.alerts.telegram_enabled
            and bool(sec.telegram_bot_token)
            and bool(sec.telegram_chat_id)
        )

    def send_text(self, text: str) -> bool:
        if not self.is_ready:
            return False
        token = self.settings.secrets.telegram_bot_token
        chat_id = self.settings.secrets.telegram_chat_id
        url = f"https://api.telegram.org/bot{token}/sendMessage"
        try:
            with httpx.Client(timeout=10.0) as client:
                r = client.post(url, json={"chat_id": chat_id, "text": text})
                r.raise_for_status()
            return True
        except Exception as exc:  # noqa: BLE001
            # Never log token or URL
            logger.warning("Telegram send failed: %s", type(exc).__name__)
            return False

    @staticmethod
    def format_signal_card(sig: dict[str, Any]) -> str:
        guide = sig.get("option_guide") or {}
        oos = sig.get("oos_stats") or {}
        risk_pts = abs(float(sig["entry_trigger"]) - float(sig["stop"]))
        tp_pts = abs(float(sig["target"]) - float(sig["entry_trigger"]))
        lines = [
            f"{sig['symbol']} . {sig['side']} . {sig['timeframe']}   score {sig['score']}",
            f"Enter ({sig['entry_mode']}): {sig['entry_trigger']} (valid until {sig['valid_until'][11:16]})",
            f"Stop-loss: {sig['stop']} (-{risk_pts:.1f} pts)",
            f"Target: {sig['target']} (+{tp_pts:.1f} pts, {sig['rr_target']}R)",
            f"Why: {sig['notes']}",
        ]
        if oos.get("trades"):
            lines.append(
                f"History: {sig['strategy']} {oos['trades']} trades OOS, win {oos.get('win_rate', 0):.0f}%, exp {oos.get('expectancy_R', 0):+.2f}R"
            )
        if guide.get("trading_symbol"):
            prem = guide.get("live_premium")
            sl = guide.get("approx_sl")
            prem_s = f"~ prem {prem}, approx SL {sl}" if prem is not None else "(approximate guide)"
            lines.append(f"Option guide: {guide['trading_symbol']} {prem_s}")
        lines.append("Setup, not a prediction. Not financial advice.")
        return "\n".join(lines)

    def send_signal_card(self, sig: dict[str, Any]) -> bool:
        return self.send_text(self.format_signal_card(sig))

    def send_signal_resolution(self, event: dict[str, Any]) -> bool:
        msg = (
            f"Resolved: {event.get('symbol')} {event.get('strategy')} -> "
            f"{event.get('status')} ({event.get('r_mult', 0):+.2f}R)"
        )
        return self.send_text(msg)

    def send_outage_alert(self, reason: str, now: datetime | None = None) -> bool:
        cur = now or datetime.utcnow()
        cooldown = timedelta(minutes=self.settings.alerts.outage_cooldown_minutes)
        if self._last_outage_sent is not None and (cur - self._last_outage_sent) < cooldown:
            return False
        ok = self.send_text(f"SetupScout Data/Login Alert: {reason}")
        if ok:
            self._last_outage_sent = cur
        return ok
