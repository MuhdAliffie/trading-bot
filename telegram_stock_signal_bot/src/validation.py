from __future__ import annotations

import pandas as pd

import config
from src.utils import now_local


def validate_ohlcv(df: pd.DataFrame) -> dict:
    warnings: list[str] = []
    serious: list[str] = []
    result = {
        "is_valid": False,
        "warnings": warnings,
        "serious_warnings": serious,
        "latest_date": None,
        "latest_price": None,
        "row_count": 0,
        "is_stale": True,
        "severe_drop": False,
        "not_enough_history": True,
    }
    if df is None or df.empty:
        serious.append("empty price data")
        return result

    required = ["Open", "High", "Low", "Close", "Volume"]
    missing = [column for column in required if column not in df.columns]
    if missing:
        serious.append(f"missing columns: {', '.join(missing)}")
        return result

    frame = df.dropna(subset=["Close"]).copy()
    if frame.empty:
        serious.append("all close prices are missing")
        return result

    result["row_count"] = int(len(frame))
    result["latest_date"] = frame.index.max().date().isoformat()
    result["latest_price"] = float(frame["Close"].iloc[-1])
    if len(frame) < config.MIN_HISTORY_ROWS:
        warnings.append("not enough historical data")
        result["not_enough_history"] = True
    else:
        result["not_enough_history"] = False

    if (frame[["Open", "High", "Low", "Close"]] <= 0).any().any():
        serious.append("non-positive OHLC price found")
    if (frame["High"] < frame["Low"]).any():
        serious.append("high price below low price found")
    if frame[required].isna().mean().max() > 0.05:
        warnings.append("more than 5% missing OHLCV values")

    latest_date = frame.index.max().date()
    stale_days = (now_local().date() - latest_date).days
    if stale_days > config.MAX_STALE_DATA_DAYS:
        serious.append(f"latest data is stale by {stale_days} days")
        result["is_stale"] = True
    else:
        result["is_stale"] = False

    if len(frame) >= 6:
        five_day_return = frame["Close"].iloc[-1] / frame["Close"].iloc[-6] - 1
        if five_day_return <= config.SEVERE_DROP_5D:
            warnings.append(f"severe 5-day price drop: {five_day_return:.1%}")
            result["severe_drop"] = True

    result["is_valid"] = not serious and not result["not_enough_history"]
    return result

