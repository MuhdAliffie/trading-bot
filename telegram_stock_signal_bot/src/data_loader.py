from __future__ import annotations

import hashlib
import logging
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

import config
from src.utils import ensure_directories, safe_ticker_filename, today_string

logger = logging.getLogger(__name__)


def cache_file_path(
    ticker: str,
    start_date: str,
    end_date: str | None,
    cache_dir: Path | None = None,
) -> Path:
    ensure_directories()
    end = end_date or today_string()
    filename = f"{safe_ticker_filename(ticker)}_{start_date}_{end}.csv"
    return (cache_dir or config.OHLCV_CACHE_DIR) / filename


def is_cache_fresh(path: Path, expiry_days: int) -> bool:
    if not path.exists():
        return False
    modified = datetime.fromtimestamp(path.stat().st_mtime)
    return datetime.now() - modified <= timedelta(days=expiry_days)


def load_price_cache(path: Path) -> pd.DataFrame:
    frame = pd.read_csv(path, parse_dates=["Date"])
    frame = frame.set_index("Date").sort_index()
    return normalize_ohlcv(frame)


def save_price_cache(df: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    output = normalize_ohlcv(df).copy()
    output.index.name = "Date"
    output.reset_index().to_csv(path, index=False)


def normalize_ohlcv(df: pd.DataFrame) -> pd.DataFrame:
    if isinstance(df.columns, pd.MultiIndex):
        df = df.copy()
        df.columns = [column[0] for column in df.columns]
    rename_map = {column: column.title().replace(" ", "_") for column in df.columns}
    df = df.rename(columns=rename_map)
    if "Adj_Close" in df.columns and "Close" not in df.columns:
        df["Close"] = df["Adj_Close"]
    required = ["Open", "High", "Low", "Close", "Volume"]
    for column in required:
        if column not in df.columns:
            df[column] = np.nan
    df = df[required].copy()
    df.index = pd.to_datetime(df.index)
    return df.sort_index()


def generate_synthetic_ohlcv(
    ticker: str,
    start_date: str,
    end_date: str | None = None,
    periods: int = 320,
) -> pd.DataFrame:
    """Deterministic dry-run data that avoids network calls."""
    end = pd.Timestamp(end_date or today_string())
    dates = pd.bdate_range(end=end, periods=periods)
    seed = int(hashlib.sha256(ticker.encode("utf-8")).hexdigest()[:8], 16)
    rng = np.random.default_rng(seed)
    base = 20 + seed % 180
    drift = 0.0006 + ((seed % 7) - 2) * 0.00008
    noise = rng.normal(drift, 0.018, len(dates))
    close = base * np.exp(np.cumsum(noise))
    open_ = close * (1 + rng.normal(0, 0.004, len(dates)))
    high = np.maximum(open_, close) * (1 + rng.uniform(0.001, 0.02, len(dates)))
    low = np.minimum(open_, close) * (1 - rng.uniform(0.001, 0.02, len(dates)))
    volume = rng.integers(500_000, 8_000_000, len(dates))
    frame = pd.DataFrame(
        {
            "Open": open_,
            "High": high,
            "Low": low,
            "Close": close,
            "Volume": volume,
        },
        index=dates,
    )
    frame.index.name = "Date"
    return frame.round(4)


def download_yfinance(ticker: str, start_date: str, end_date: str | None) -> pd.DataFrame:
    try:
        import yfinance as yf
    except ImportError as exc:
        raise RuntimeError("yfinance is not installed. Run pip install -r requirements.txt.") from exc
    frame = yf.download(
        ticker,
        start=start_date,
        end=end_date,
        interval=config.PRICE_INTERVAL,
        auto_adjust=False,
        progress=False,
        threads=False,
    )
    if frame.empty:
        raise RuntimeError(f"No price data returned for {ticker}.")
    return normalize_ohlcv(frame)


def load_price_data(
    ticker: str,
    start_date: str | None = None,
    end_date: str | None = None,
    use_cache: bool | None = None,
    refresh_data: bool | None = None,
    cache_expiry_days: int | None = None,
    dry_run: bool = False,
) -> tuple[pd.DataFrame, list[str]]:
    start = start_date or config.START_DATE
    end = end_date or config.END_DATE
    use_cache = config.USE_CACHE if use_cache is None else use_cache
    refresh_data = config.REFRESH_DATA if refresh_data is None else refresh_data
    expiry = config.CACHE_EXPIRY_DAYS if cache_expiry_days is None else cache_expiry_days
    path = cache_file_path(ticker, start, end)
    warnings: list[str] = []

    if dry_run:
        logger.info("Using dry-run synthetic data for %s", ticker)
        return generate_synthetic_ohlcv(ticker, start, end), ["dry-run synthetic data"]

    if use_cache and not refresh_data and is_cache_fresh(path, expiry):
        logger.info("Cache hit for %s: %s", ticker, path)
        return load_price_cache(path), warnings

    logger.info("Cache miss for %s", ticker)
    try:
        frame = download_yfinance(ticker, start, end)
        if use_cache:
            save_price_cache(frame, path)
        return frame, warnings
    except Exception as exc:
        warning = f"{ticker}: download failed: {exc}"
        logger.exception(warning)
        warnings.append(warning)
        if use_cache and path.exists() and config.ALLOW_STALE_CACHE:
            warnings.append("used stale cache after download failure")
            return load_price_cache(path), warnings
        raise
