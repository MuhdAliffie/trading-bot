from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd

import config
from src.utils import ensure_directories


DAILY_OUTPUT_FILES = [
    "latest_signals.csv",
    "strong_signals.csv",
    "holdings_alerts.csv",
    "overbought_oversold.csv",
    "market_condition_evaluation.csv",
    "run_summary.json",
]


def clear_daily_outputs(outputs_dir: Path | None = None) -> list[Path]:
    """Remove daily CSV/JSON outputs without touching cache, state, or logs."""
    ensure_directories()
    target_dir = outputs_dir or config.OUTPUTS_DIR
    removed: list[Path] = []
    for filename in DAILY_OUTPUT_FILES:
        path = target_dir / filename
        if path.exists() and path.is_file():
            path.unlink()
            removed.append(path)
    return removed


def save_dataframe(df: pd.DataFrame, filename: str) -> Path:
    ensure_directories()
    path = config.OUTPUTS_DIR / filename
    df.to_csv(path, index=False)
    return path


def save_json(payload: dict[str, Any], filename: str) -> Path:
    ensure_directories()
    path = config.OUTPUTS_DIR / filename
    path.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
    return path


def load_output_csv(filename: str) -> pd.DataFrame:
    path = config.OUTPUTS_DIR / filename
    if not path.exists():
        return pd.DataFrame()
    return pd.read_csv(path)
