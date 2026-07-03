from __future__ import annotations

import logging
import re
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import config


def ensure_directories() -> None:
    for path in [
        config.DATA_DIR,
        config.UNIVERSE_DIR,
        config.OHLCV_CACHE_DIR,
        config.STATE_DIR,
        config.OUTPUTS_DIR,
        config.LOGS_DIR,
    ]:
        path.mkdir(parents=True, exist_ok=True)


def setup_logging() -> logging.Logger:
    ensure_directories()
    log_path = config.LOGS_DIR / "signal_bot.log"
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
        handlers=[
            logging.FileHandler(log_path, encoding="utf-8"),
            logging.StreamHandler(),
        ],
    )
    return logging.getLogger("telegram_stock_signal_bot")


def now_local() -> datetime:
    return datetime.now(ZoneInfo(config.TIMEZONE))


def today_string() -> str:
    return now_local().date().isoformat()


def safe_ticker_filename(ticker: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", ticker.strip().upper()).strip("_")


def normalize_ticker(ticker: str) -> str:
    return ticker.strip().upper()


def parse_hhmm(value: str) -> tuple[int, int]:
    hour_text, minute_text = value.strip().split(":", 1)
    return int(hour_text), int(minute_text)


def project_path(*parts: str) -> Path:
    return config.BASE_DIR.joinpath(*parts)

