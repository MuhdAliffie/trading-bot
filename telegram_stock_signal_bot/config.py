from __future__ import annotations

import os
from pathlib import Path

try:
    import truststore

    truststore.inject_into_ssl()
except Exception:  # pragma: no cover - optional local SSL compatibility helper
    pass

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover - optional dependency at import time
    load_dotenv = None


BASE_DIR = Path(__file__).resolve().parent
if load_dotenv:
    load_dotenv(BASE_DIR / ".env")


def _bool_env(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "y", "on"}


def _list_env(name: str, default: list[str]) -> list[str]:
    value = os.getenv(name)
    if not value:
        return default
    return [item.strip() for item in value.split(",") if item.strip()]


def _int_env(name: str, default: int) -> int:
    return int(os.getenv(name, str(default)))


def _float_env(name: str, default: float) -> float:
    return float(os.getenv(name, str(default)))


DATA_DIR = BASE_DIR / "data"
CACHE_DIR = DATA_DIR / "cache"
OHLCV_CACHE_DIR = CACHE_DIR / "ohlcv"
UNIVERSE_DIR = DATA_DIR / "universe"
STATE_DIR = DATA_DIR / "state"
OUTPUTS_DIR = BASE_DIR / "outputs"
LOGS_DIR = BASE_DIR / "logs"

REGIONS = ["Malaysia", "US"]

DEFAULT_STRATEGIES = [
    "Supertrend",
    "EMA_Crossover",
    "Donchian_Channel",
    "ATR_Breakout",
    "VWAP",
    "MACD",
]

SELECTED_STRATEGIES = _list_env("SELECTED_STRATEGIES", DEFAULT_STRATEGIES)

STRATEGY_PARAMS = {
    "Supertrend": {"atr_period": 10, "multiplier": 3.0},
    "EMA_Crossover": {"fast": 20, "slow": 50},
    "Donchian_Channel": {"period": 20},
    "ATR_Breakout": {"atr_period": 14, "multiplier": 1.5},
    "VWAP": {"period": 20},
    "MACD": {"fast": 12, "slow": 26, "signal": 9},
}

START_DATE = os.getenv("START_DATE", "2021-01-01")
END_DATE = os.getenv("END_DATE") or None
PRICE_INTERVAL = "1d"

USE_CACHE = _bool_env("USE_CACHE", True)
CACHE_EXPIRY_DAYS = int(os.getenv("CACHE_EXPIRY_DAYS", "1"))
REFRESH_DATA = _bool_env("REFRESH_DATA", False)
ALLOW_STALE_CACHE = _bool_env("ALLOW_STALE_CACHE", True)

MIN_COMPLETED_TRADES = int(os.getenv("MIN_COMPLETED_TRADES", "5"))
RECENT_SIGNAL_DAYS = int(os.getenv("RECENT_SIGNAL_DAYS", "7"))
MAX_STALE_DATA_DAYS = int(os.getenv("MAX_STALE_DATA_DAYS", "7"))
MIN_HISTORY_ROWS = int(os.getenv("MIN_HISTORY_ROWS", "120"))
MAX_DRAWDOWN_LIMIT = float(os.getenv("MAX_DRAWDOWN_LIMIT", "-0.30"))
SEVERE_DRAWDOWN_LIMIT = float(os.getenv("SEVERE_DRAWDOWN_LIMIT", "-0.45"))
SEVERE_DROP_5D = float(os.getenv("SEVERE_DROP_5D", "-0.10"))
REQUIRE_EXCESS_RETURN_FOR_STRONG_BUY = _bool_env(
    "REQUIRE_EXCESS_RETURN_FOR_STRONG_BUY", False
)

ENABLE_NEWS_FILTER = _bool_env("ENABLE_NEWS_FILTER", False)

ENABLE_OVERBOUGHT_OVERSOLD_ANALYSIS = _bool_env("ENABLE_OVERBOUGHT_OVERSOLD_ANALYSIS", True)
RSI_PERIOD = _int_env("RSI_PERIOD", 14)
RSI_OVERSOLD = _float_env("RSI_OVERSOLD", 30)
RSI_EXTREME_OVERSOLD = _float_env("RSI_EXTREME_OVERSOLD", 20)
RSI_OVERBOUGHT = _float_env("RSI_OVERBOUGHT", 70)
RSI_EXTREME_OVERBOUGHT = _float_env("RSI_EXTREME_OVERBOUGHT", 80)
STOCH_K_PERIOD = _int_env("STOCH_K_PERIOD", 14)
STOCH_D_PERIOD = _int_env("STOCH_D_PERIOD", 3)
STOCH_SMOOTHING = _int_env("STOCH_SMOOTHING", 3)
STOCH_OVERSOLD = _float_env("STOCH_OVERSOLD", 20)
STOCH_OVERBOUGHT = _float_env("STOCH_OVERBOUGHT", 80)
WILLIAMS_R_PERIOD = _int_env("WILLIAMS_R_PERIOD", 14)
WILLIAMS_R_OVERSOLD = _float_env("WILLIAMS_R_OVERSOLD", -80)
WILLIAMS_R_OVERBOUGHT = _float_env("WILLIAMS_R_OVERBOUGHT", -20)
BOLLINGER_PERIOD = _int_env("BOLLINGER_PERIOD", 20)
BOLLINGER_STD_DEV = _float_env("BOLLINGER_STD_DEV", 2.0)
MFI_PERIOD = _int_env("MFI_PERIOD", 14)
MFI_OVERSOLD = _float_env("MFI_OVERSOLD", 20)
MFI_OVERBOUGHT = _float_env("MFI_OVERBOUGHT", 80)
MIN_CONDITION_CONFIRMATIONS = _int_env("MIN_CONDITION_CONFIRMATIONS", 2)
MIN_ACTIONABLE_CONFIRMATIONS = _int_env("MIN_ACTIONABLE_CONFIRMATIONS", 1)
OVERSOLD_SCORE_THRESHOLD = _float_env("OVERSOLD_SCORE_THRESHOLD", 50)
OVERBOUGHT_SCORE_THRESHOLD = _float_env("OVERBOUGHT_SCORE_THRESHOLD", 50)
STRONG_CONDITION_SCORE_THRESHOLD = _float_env("STRONG_CONDITION_SCORE_THRESHOLD", 70)

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")

RUN_MALAYSIA_AFTER_CLOSE_TIME = os.getenv("RUN_MALAYSIA_AFTER_CLOSE_TIME", "18:30")
RUN_US_AFTER_CLOSE_TIME = os.getenv("RUN_US_AFTER_CLOSE_TIME", "06:30")
TIMEZONE = os.getenv("TIMEZONE", "Asia/Kuala_Lumpur")

DEFAULT_TOP_N = int(os.getenv("DEFAULT_TOP_N", "10"))
DEFAULT_WATCHLIST_TOP_N = int(os.getenv("DEFAULT_WATCHLIST_TOP_N", "100"))
