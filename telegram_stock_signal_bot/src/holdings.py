from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import config
from src.utils import ensure_directories, normalize_ticker


DEFAULT_DB_PATH = config.STATE_DIR / "bot_state.sqlite"


def _connect(db_path: Path | None = None) -> sqlite3.Connection:
    ensure_directories()
    path = db_path or DEFAULT_DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    return connection


def init_db(db_path: Path | None = None) -> None:
    with _connect(db_path) as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS holdings (
                ticker TEXT PRIMARY KEY,
                market TEXT NOT NULL,
                quantity REAL NOT NULL,
                average_price REAL NOT NULL,
                date_added TEXT NOT NULL,
                notes TEXT DEFAULT ''
            )
            """
        )


def add_holding(
    ticker: str,
    market: str,
    quantity: float,
    average_price: float,
    notes: str = "",
    db_path: Path | None = None,
) -> None:
    init_db(db_path)
    clean_ticker = normalize_ticker(ticker)
    now = datetime.now(UTC).isoformat(timespec="seconds")
    with _connect(db_path) as connection:
        connection.execute(
            """
            INSERT INTO holdings (ticker, market, quantity, average_price, date_added, notes)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(ticker) DO UPDATE SET
                market = excluded.market,
                quantity = excluded.quantity,
                average_price = excluded.average_price,
                notes = excluded.notes
            """,
            (clean_ticker, market, float(quantity), float(average_price), now, notes),
        )


def update_holding(
    ticker: str,
    quantity: float,
    average_price: float,
    db_path: Path | None = None,
) -> bool:
    init_db(db_path)
    with _connect(db_path) as connection:
        cursor = connection.execute(
            "UPDATE holdings SET quantity = ?, average_price = ? WHERE ticker = ?",
            (float(quantity), float(average_price), normalize_ticker(ticker)),
        )
        return cursor.rowcount > 0


def remove_holding(ticker: str, db_path: Path | None = None) -> bool:
    init_db(db_path)
    with _connect(db_path) as connection:
        cursor = connection.execute(
            "DELETE FROM holdings WHERE ticker = ?",
            (normalize_ticker(ticker),),
        )
        return cursor.rowcount > 0


def clear_holdings(db_path: Path | None = None) -> None:
    init_db(db_path)
    with _connect(db_path) as connection:
        connection.execute("DELETE FROM holdings")


def list_holdings(db_path: Path | None = None) -> list[dict]:
    init_db(db_path)
    with _connect(db_path) as connection:
        rows = connection.execute(
            "SELECT ticker, market, quantity, average_price, date_added, notes FROM holdings ORDER BY ticker"
        ).fetchall()
    return [dict(row) for row in rows]


def holdings_by_ticker(db_path: Path | None = None) -> dict[str, dict]:
    return {row["ticker"]: row for row in list_holdings(db_path)}

