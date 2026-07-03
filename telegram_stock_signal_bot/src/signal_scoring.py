from __future__ import annotations

import math
from typing import Any

import config


def _get(row: Any, key: str, default: Any = None) -> Any:
    if hasattr(row, "get"):
        return row.get(key, default)
    return getattr(row, key, default)


def _bounded(value: float, low: float = 0.0, high: float = 10.0) -> float:
    return max(low, min(high, value))


def score_signal(row: Any, data_quality_row: Any = None, holding: dict | None = None) -> dict:
    latest_signal = str(_get(row, "latest_signal", "HOLD"))
    trade_count = float(_get(row, "num_completed_trades", 0) or 0)
    total_return = float(_get(row, "total_return", 0) or 0)
    excess_return = float(_get(row, "excess_return", 0) or 0)
    sharpe = float(_get(row, "sharpe_ratio", 0) or 0)
    drawdown = float(_get(row, "max_drawdown", 0) or 0)
    win_rate = float(_get(row, "win_rate", 0) or 0)
    profit_factor = _get(row, "profit_factor", 0) or 0
    is_stale = bool(_get(row, "is_stale", False))
    serious = bool(_get(row, "serious_data_warning", False))
    warnings = str(_get(row, "data_quality_warnings", "") or "")

    latest_signal_score = {"BUY": 10.0, "HOLD": 4.0, "SELL": 1.5}.get(latest_signal, 3.0)
    trade_count_score = _bounded(trade_count / max(config.MIN_COMPLETED_TRADES, 1) * 10)
    return_score = _bounded(max(total_return, 0) / 0.50 * 10)
    excess_return_score = _bounded((excess_return + 0.10) / 0.40 * 10)
    sharpe_score = _bounded((sharpe + 0.50) / 2.50 * 10)
    drawdown_score = _bounded((abs(config.SEVERE_DRAWDOWN_LIMIT) - abs(min(drawdown, 0))) / abs(config.SEVERE_DRAWDOWN_LIMIT) * 10)
    win_rate_score = _bounded(win_rate * 10)

    if isinstance(profit_factor, str):
        profit_factor = float("inf") if profit_factor.lower() == "inf" else float(profit_factor or 0)
    profit_factor_score = 10.0 if math.isinf(float(profit_factor)) else _bounded(float(profit_factor) / 2 * 10)

    if serious or is_stale:
        data_quality_score = 0.0
    elif warnings:
        data_quality_score = 6.0
    else:
        data_quality_score = 10.0

    if not holding:
        holding_risk_score = 10.0
    elif latest_signal == "SELL" or drawdown <= config.SEVERE_DRAWDOWN_LIMIT:
        holding_risk_score = 0.0
    elif total_return < 0 and sharpe < 0:
        holding_risk_score = 3.0
    else:
        holding_risk_score = 7.0

    components = {
        "latest_signal_score": latest_signal_score,
        "trade_count_score": trade_count_score,
        "return_score": return_score,
        "excess_return_score": excess_return_score,
        "sharpe_score": sharpe_score,
        "drawdown_score": drawdown_score,
        "win_rate_score": win_rate_score,
        "profit_factor_score": profit_factor_score,
        "data_quality_score": data_quality_score,
        "holding_risk_score": holding_risk_score,
    }
    components["score"] = round(sum(components.values()), 2)
    return components


def label_signal(row: Any, score: dict | float, holding: dict | None = None) -> str:
    score_value = float(score.get("score", 0) if isinstance(score, dict) else score)
    latest_signal = str(_get(row, "latest_signal", "HOLD"))
    signal_is_recent = bool(_get(row, "signal_is_recent", False))
    num_trades = int(_get(row, "num_completed_trades", 0) or 0)
    total_return = float(_get(row, "total_return", 0) or 0)
    excess_return = float(_get(row, "excess_return", 0) or 0)
    sharpe = float(_get(row, "sharpe_ratio", 0) or 0)
    drawdown = float(_get(row, "max_drawdown", 0) or 0)
    serious = bool(_get(row, "serious_data_warning", False))
    warning = str(_get(row, "reliability_warning", "") or "")
    is_stale = bool(_get(row, "is_stale", False))
    not_enough_history = bool(_get(row, "not_enough_history", False))
    open_position_only = bool(_get(row, "open_position_only", False))
    severe_drop = bool(_get(row, "severe_drop", False))

    if holding and latest_signal == "SELL" and signal_is_recent:
        return "Sell Alert"

    if holding and (serious or is_stale or severe_drop or drawdown <= config.SEVERE_DRAWDOWN_LIMIT or (total_return < 0 and sharpe < 0)):
        return "Risk Alert"

    if (
        num_trades < config.MIN_COMPLETED_TRADES
        or not signal_is_recent
        or not_enough_history
        or is_stale
        or open_position_only
    ):
        return "Insufficient Evidence"

    strong_buy_ok = (
        latest_signal == "BUY"
        and total_return > 0
        and sharpe > 0
        and drawdown >= config.MAX_DRAWDOWN_LIMIT
        and not serious
        and not warning
        and score_value >= 70
    )
    if config.REQUIRE_EXCESS_RETURN_FOR_STRONG_BUY:
        strong_buy_ok = strong_buy_ok and excess_return > 0
    if strong_buy_ok:
        return "Strong Buy"

    if latest_signal == "BUY" and not serious:
        return "Watch"

    if holding:
        return "Hold"

    if latest_signal == "SELL" or total_return < 0 or drawdown <= config.MAX_DRAWDOWN_LIMIT:
        return "Avoid"

    return "Watch"

