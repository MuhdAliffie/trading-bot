from __future__ import annotations

import csv
from pathlib import Path

import pandas as pd

import config
from src.utils import ensure_directories


WATCHLIST_FILES = {
    "Malaysia": "malaysia_watchlist.csv",
    "US": "us_watchlist.csv",
}

STARTER_WATCHLISTS = {
    "Malaysia": [
        {"ticker": "1155.KL", "company_name": "Malayan Banking", "region": "Malaysia", "sector": "Financials"},
        {"ticker": "1023.KL", "company_name": "CIMB Group", "region": "Malaysia", "sector": "Financials"},
        {"ticker": "5347.KL", "company_name": "Tenaga Nasional", "region": "Malaysia", "sector": "Utilities"},
        {"ticker": "6947.KL", "company_name": "CelcomDigi", "region": "Malaysia", "sector": "Telecommunications"},
    ],
    "US": [
        {"ticker": "AAPL", "company_name": "Apple", "region": "US", "sector": "Technology"},
        {"ticker": "MSFT", "company_name": "Microsoft", "region": "US", "sector": "Technology"},
        {"ticker": "NVDA", "company_name": "NVIDIA", "region": "US", "sector": "Technology"},
        {"ticker": "AMZN", "company_name": "Amazon", "region": "US", "sector": "Consumer Discretionary"},
    ],
}

REQUIRED_COLUMNS = ["ticker", "company_name", "region", "sector"]


def ensure_watchlist_files() -> None:
    ensure_directories()
    for region, filename in WATCHLIST_FILES.items():
        path = config.UNIVERSE_DIR / filename
        if path.exists():
            continue
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=REQUIRED_COLUMNS)
            writer.writeheader()
            writer.writerows(STARTER_WATCHLISTS[region])


def _validate_markets(markets: list[str] | None) -> list[str]:
    selected = markets or config.REGIONS
    unknown = sorted(set(selected) - set(config.REGIONS))
    if unknown:
        raise ValueError(f"Unsupported markets: {', '.join(unknown)}. Use Malaysia and/or US.")
    return selected


def load_universe(markets: list[str] | None = None) -> pd.DataFrame:
    ensure_watchlist_files()
    selected = _validate_markets(markets)
    frames: list[pd.DataFrame] = []
    for region in selected:
        path = config.UNIVERSE_DIR / WATCHLIST_FILES[region]
        frame = pd.read_csv(path)
        missing = [column for column in REQUIRED_COLUMNS if column not in frame.columns]
        if missing:
            raise ValueError(f"{path} is missing columns: {', '.join(missing)}")
        frame = frame[REQUIRED_COLUMNS].copy()
        frame["region"] = region
        frames.append(frame)
    if not frames:
        return pd.DataFrame(columns=REQUIRED_COLUMNS)
    universe = pd.concat(frames, ignore_index=True)
    universe["ticker"] = universe["ticker"].astype(str).str.strip().str.upper()
    universe = universe[universe["ticker"] != ""].drop_duplicates("ticker")
    return universe.reset_index(drop=True)


def watchlist_path(region: str) -> Path:
    return config.UNIVERSE_DIR / WATCHLIST_FILES[region]

