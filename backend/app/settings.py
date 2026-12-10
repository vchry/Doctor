"""Configuration loader for SetupScout (.env secrets + config.yaml settings)."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel, Field, model_validator

ROOT_DIR = Path(__file__).resolve().parents[2]
load_dotenv(ROOT_DIR / ".env")


class AppSection(BaseModel):
    name: str = "SetupScout"
    timezone: str = "Asia/Kolkata"
    host: str = "127.0.0.1"
    port: int = 8000
    db_path: str = "data/setupscout.db"


class DataSection(BaseModel):
    primary_provider: str = "angel_one"
    fallback_provider: str = "yahoo"
    symbols: list[str] = Field(default_factory=lambda: ["NIFTY", "BANKNIFTY"])
    timeframes: list[str] = Field(default_factory=lambda: ["5m", "15m"])
    instrument_master_url: str = (
        "https://margincalculator.angelbroking.com/OpenAPI_File/files/OpenAPIScripMaster.json"
    )
    instrument_master_cache: str = "data/instrument_master.json"
    holidays: list[str] = Field(default_factory=list)
    special_sessions: dict[str, list[str]] = Field(default_factory=dict)


class SessionSection(BaseModel):
    market_open: str = "09:15"
    market_close: str = "15:30"
    entry_cutoff: str = "14:45"
    squareoff_time: str = "15:15"
    stale_after_minutes: int = 10

    @model_validator(mode="after")
    def validate_session_order(self) -> "SessionSection":
        if not (self.market_open < self.entry_cutoff < self.squareoff_time <= self.market_close):
            raise ValueError(
                "Session times must satisfy market_open < entry_cutoff < squareoff_time <= market_close"
            )
        return self


class CostsSection(BaseModel):
    last_verified: str = "2026-01-01"
    cost_bps_round_trip: float = Field(default=8.0, ge=0.0)
    slippage_bps_per_side: float = Field(default=1.0, ge=0.0)
    min_risk_bps: float = Field(default=10.0, ge=0.0)
    risk_pct_per_trade: float = Field(default=1.0, gt=0.0, le=10.0)


class BacktestSection(BaseModel):
    in_sample_split: float = Field(default=0.70, ge=0.1, le=0.95)
    min_trades_warning: int = Field(default=100, ge=1)
    periods: dict[str, list[str]] = Field(
        default_factory=lambda: {
            "oldest": ["2022-11-02", "2024-04-30"],
            "middle": ["2024-05-01", "2025-12-10"],
            "vault": ["2025-12-11", "2026-12-10"],
        }
    )


class RankerSection(BaseModel):
    max_active_per_symbol: int = Field(default=1, ge=1)
    max_cards_per_symbol_per_day: int = Field(default=2, ge=1)
    require_positive_oos: bool = True
    confluence_window_minutes: int = Field(default=20, ge=0)


class OptionsSection(BaseModel):
    moneyness: str = "ATM"
    expiry_preference: str = "nearest_weekly"
    assumed_atm_delta: float = Field(default=0.50, gt=0.0, le=1.0)


class AlertsSection(BaseModel):
    telegram_enabled: bool = True
    outage_cooldown_minutes: int = Field(default=15, ge=1)
    sound_enabled: bool = True
    browser_notifications: bool = True


class Secrets(BaseModel):
    angel_api_key: str = ""
    angel_client_id: str = ""
    angel_pin: str = ""
    angel_totp_secret: str = ""
    fyers_app_id: str = ""
    fyers_secret_id: str = ""
    fyers_access_token: str = ""
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""

    @classmethod
    def from_env(cls) -> "Secrets":
        return cls(
            angel_api_key=os.getenv("ANGEL_API_KEY", ""),
            angel_client_id=os.getenv("ANGEL_CLIENT_ID", ""),
            angel_pin=os.getenv("ANGEL_PIN", ""),
            angel_totp_secret=os.getenv("ANGEL_TOTP_SECRET", ""),
            fyers_app_id=os.getenv("FYERS_APP_ID", ""),
            fyers_secret_id=os.getenv("FYERS_SECRET_ID", ""),
            fyers_access_token=os.getenv("FYERS_ACCESS_TOKEN", ""),
            telegram_bot_token=os.getenv("TELEGRAM_BOT_TOKEN", ""),
            telegram_chat_id=os.getenv("TELEGRAM_CHAT_ID", ""),
        )

    def masked_status(self) -> dict[str, bool]:
        """Return only whether each secret is configured, never the value."""
        return {
            "angel_configured": bool(
                self.angel_api_key
                and self.angel_client_id
                and self.angel_pin
                and self.angel_totp_secret
            ),
            "fyers_configured": bool(self.fyers_app_id and self.fyers_access_token),
            "telegram_configured": bool(self.telegram_bot_token and self.telegram_chat_id),
        }


class Settings(BaseModel):
    app: AppSection = Field(default_factory=AppSection)
    data: DataSection = Field(default_factory=DataSection)
    session: SessionSection = Field(default_factory=SessionSection)
    costs: CostsSection = Field(default_factory=CostsSection)
    backtest: BacktestSection = Field(default_factory=BacktestSection)
    ranker: RankerSection = Field(default_factory=RankerSection)
    options: OptionsSection = Field(default_factory=OptionsSection)
    strategies: dict[str, dict[str, Any]] = Field(default_factory=dict)
    alerts: AlertsSection = Field(default_factory=AlertsSection)
    secrets: Secrets = Field(default_factory=Secrets.from_env)

    def resolve_path(self, rel_or_abs: str) -> Path:
        p = Path(rel_or_abs)
        return p if p.is_absolute() else (ROOT_DIR / p)

    def public_dict(self) -> dict[str, Any]:
        """Return config dict excluding secrets."""
        return self.model_dump(exclude={"secrets"})


def get_config_path() -> Path:
    env_path = os.getenv("SETUPSCOUT_CONFIG")
    if env_path:
        return Path(env_path)
    return ROOT_DIR / "config.yaml"


def load_settings(config_path: Path | None = None) -> Settings:
    path = config_path or get_config_path()
    raw: dict[str, Any] = {}
    if path.exists():
        with path.open("r", encoding="utf-8") as fh:
            raw = yaml.safe_load(fh) or {}
    return Settings(**raw, secrets=Secrets.from_env())


def save_settings(settings: Settings, config_path: Path | None = None) -> None:
    path = config_path or get_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        yaml.safe_dump(settings.public_dict(), fh, sort_keys=False, allow_unicode=True)


_cached_settings: Settings | None = None


def get_settings(reload: bool = False) -> Settings:
    global _cached_settings
    if _cached_settings is None or reload:
        _cached_settings = load_settings()
    return _cached_settings
