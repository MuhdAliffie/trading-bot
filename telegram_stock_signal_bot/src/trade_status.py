from __future__ import annotations

import pandas as pd

from src.analysis_browser import normalize_requested_ticker


STATUSES = {
    "BUY_MORE_CANDIDATE", "HOLD", "WATCH_CLOSELY", "TAKE_PARTIAL_PROFIT",
    "SELL_REVIEW", "STOP_LOSS_WARNING", "INSUFFICIENT_DATA",
}


def _bool(value) -> bool:
    return value is True or str(value).strip().lower() in {"true", "1", "yes"}


def _text(value, default: str = "") -> str:
    return default if value is None or pd.isna(value) or not str(value).strip() else str(value).strip()


def _float(value) -> float | None:
    try:
        return None if pd.isna(value) else float(value)
    except (TypeError, ValueError):
        return None


def _currency(market: str) -> tuple[str, str]:
    if str(market).casefold() == "malaysia":
        return "MYR", "RM"
    if str(market).casefold() == "us":
        return "USD", "$"
    return "Unknown", ""


def analyze_trade_statuses(
    holdings: list[dict], signals: pd.DataFrame, conditions: pd.DataFrame,
    ticker_input: str | None = None,
) -> list[dict]:
    ticker_filter = normalize_requested_ticker(ticker_input) if ticker_input else None
    normalized: dict[str, dict] = {}
    for holding in holdings:
        ticker = normalize_requested_ticker(holding.get("ticker", ""))
        normalized[ticker] = {**holding, "ticker": ticker}
    if ticker_filter:
        normalized = {ticker_filter: normalized[ticker_filter]} if ticker_filter in normalized else {}
    results = []
    for ticker, holding in sorted(normalized.items()):
        subset = pd.DataFrame()
        if signals is not None and not signals.empty and "ticker" in signals:
            subset = signals[signals["ticker"].astype(str).str.strip().str.upper() == ticker].copy()
        condition = None
        if conditions is not None and not conditions.empty and "ticker" in conditions:
            matches = conditions[conditions["ticker"].astype(str).str.strip().str.upper() == ticker]
            if not matches.empty:
                condition = matches.iloc[0]
        results.append(_analyze_one(holding, subset, condition))
    return results


def _analyze_one(holding: dict, signals: pd.DataFrame, condition: pd.Series | None) -> dict:
    ticker, market = holding["ticker"], holding.get("market", "")
    quantity = float(holding.get("quantity", 0) or 0)
    entry = float(holding.get("average_price", 0) or 0)
    currency, symbol = _currency(market)
    market_warning = [] if currency != "Unknown" else ["Holding market is invalid; expected Malaysia or US, so currency is unknown."]
    base = {
        "ticker": ticker, "company_name": "Unavailable", "market": market, "currency": currency,
        "currency_symbol": symbol, "quantity": quantity, "average_price": entry,
        "news_context": "Unavailable: no news provider is configured.",
    }
    if signals.empty:
        return base | {
            "company_name": holding.get("company_name") or "Unavailable",
            "current_price": None, "position_value": None, "unrealised_value": None, "unrealised_percent": None,
            "technical_signal": "Unavailable", "signal_score": None, "trend_direction": "Unknown",
            "condition": "Unavailable", "strategy_signals": {},
            "risk_warnings": market_warning + ["Holding was not included in the latest analysis."],
            "suggested_status": "INSUFFICIENT_DATA", "reason": "No saved technical analysis exists for this holding. Run analysis for its market first.",
            "analysis_date": "Unavailable",
        }
    signals["score_numeric"] = pd.to_numeric(signals.get("score"), errors="coerce").fillna(-1)
    best = signals.sort_values("score_numeric", ascending=False).iloc[0]
    current = _float(best.get("current_price"))
    strategies = {}
    bullish = bearish = recent_buys = recent_sells = 0
    trend_names = {"Supertrend", "EMA_Crossover", "MACD", "VWAP"}
    warnings: list[str] = []
    warnings.extend(market_warning)
    for row in signals.to_dict("records"):
        name = _text(row.get("strategy"), "Unknown")
        signal = _text(row.get("latest_signal"), "HOLD")
        position = _bool(row.get("current_position"))
        strategies[name] = {"signal": signal, "position": "Bullish" if position else "Bearish/Flat", "score": _float(row.get("score"))}
        if name in trend_names:
            bullish += int(position); bearish += int(not position)
        if _bool(row.get("signal_is_recent")) and signal == "BUY": recent_buys += 1
        if _bool(row.get("signal_is_recent")) and signal == "SELL": recent_sells += 1
        for column in ("data_quality_warnings", "reliability_warning"):
            value = _text(row.get(column))
            if value: warnings.append(value)
    stale = any(_bool(value) for value in signals.get("is_stale", []))
    insufficient = any(_bool(value) for value in signals.get("not_enough_history", []))
    serious = any(_bool(value) for value in signals.get("serious_data_warning", []))
    if stale: warnings.append("Latest analysis is stale.")
    if insufficient: warnings.append("Historical data is insufficient.")
    if serious: warnings.append("A serious data-quality warning is present.")
    trend = "Bullish" if bullish >= 3 else "Bearish" if bearish >= 3 else "Mixed"
    condition_name = "Unavailable"
    condition_risk = ""
    reversal = False
    actionable_condition = False
    if condition is not None:
        condition_name = _text(condition.get("condition_classification"), "Unavailable")
        condition_risk = _text(condition.get("risk_warnings"))
        reversal = condition_name.endswith("REVERSAL_CONFIRMED")
        actionable_condition = _bool(condition.get("actionable_candidate"))
        if condition_risk: warnings.append(condition_risk)
    position_value = current * quantity if current is not None else None
    pnl_value = (current - entry) * quantity if current is not None else None
    pnl_percent = current / entry - 1 if current is not None and entry else None
    score = _float(best.get("score"))
    main_signal = _text(best.get("latest_signal"), "Unavailable")

    if current is None or entry <= 0 or stale or insufficient or serious:
        status = "INSUFFICIENT_DATA"
        reason = "A current price or reliable, sufficiently recent analysis is unavailable. No trade-status conclusion was made."
    elif pnl_percent <= -0.10 and bearish >= 3 and recent_sells >= 1:
        status = "STOP_LOSS_WARNING"
        reason = f"The position is down {abs(pnl_percent):.1%}; {bearish} core trend indicators are bearish and {recent_sells} recent strategy sell signal(s) are saved."
    elif bearish >= 3 and recent_sells >= 2:
        status = "SELL_REVIEW"
        reason = f"{bearish} core trend indicators and {recent_sells} recent strategy signals independently indicate bearish momentum. Review an exit; no trade is executed."
    elif pnl_percent >= 0.15 and bearish >= 2 and reversal and "OVERBOUGHT" in condition_name:
        status = "TAKE_PARTIAL_PROFIT"
        reason = f"The position has gained {pnl_percent:.1%}, at least two trend indicators have weakened, and the overbought condition has bearish reversal confirmation."
    elif actionable_condition and "OVERSOLD_REVERSAL_CONFIRMED" in condition_name and trend == "Bullish" and recent_buys >= 2 and (score or 0) >= 70 and pnl_percent > -0.10:
        status = "BUY_MORE_CANDIDATE"
        reason = f"Oversold reversal is confirmed, {bullish} core trend indicators remain bullish, {recent_buys} recent buy signals agree, and the saved score is {score:.1f}."
    elif bearish >= 2 or pnl_percent <= -0.05 or condition_risk:
        status = "WATCH_CLOSELY"
        reason = f"The position requires monitoring: P/L is {pnl_percent:+.1%}, trend is {trend.lower()}, and saved risk/condition evidence is not strong enough for an exit conclusion."
    else:
        status = "HOLD"
        reason = f"The position P/L is {pnl_percent:+.1%}; trend is {trend.lower()} and there is no confirmed multi-indicator exit condition."
    return base | {
        "company_name": _text(best.get("company_name"), "Unavailable"), "current_price": current,
        "position_value": position_value, "unrealised_value": pnl_value, "unrealised_percent": pnl_percent,
        "technical_signal": main_signal, "signal_score": score, "trend_direction": trend,
        "condition": condition_name, "strategy_signals": strategies,
        "risk_warnings": list(dict.fromkeys(warnings)), "suggested_status": status, "reason": reason,
        "analysis_date": _text(condition.get("analysis_date") if condition is not None else best.get("latest_data_date"), "Unavailable"),
    }


def format_trade_status(report: dict) -> str:
    symbol = report["currency_symbol"]
    money = lambda value: "Unavailable" if value is None else f"{symbol}{value:,.2f}"
    percent = "Unavailable" if report["unrealised_percent"] is None else f"{report['unrealised_percent']:+.2%}"
    strategies = "; ".join(f"{name}: {data['signal']} ({data['position']})" for name, data in report["strategy_signals"].items()) or "Unavailable"
    risks = "; ".join(report["risk_warnings"]) or "None saved"
    score_text = "Unavailable" if report["signal_score"] is None else f"{report['signal_score']:.2f}"
    return "\n".join([
        f"{report['ticker']} | {report['company_name']} | {report['suggested_status']}",
        f"Market: {report['market']} | Currency: {report['currency']} | Analysis: {report['analysis_date']}",
        f"Quantity: {report['quantity']:,.4g}", f"Entry: {money(report['average_price'])}",
        f"Current: {money(report['current_price'])}", f"Position value: {money(report['position_value'])}",
        f"Unrealised P/L: {money(report['unrealised_value'])} ({percent})", "",
        f"Trend: {report['trend_direction']}",
        f"Signal: {report['technical_signal']} | Score: {score_text}",
        f"Condition: {report['condition']}", f"Strategies: {strategies}",
        f"Risk: {risks}", f"News: {report['news_context']}", "", f"Reason: {report['reason']}",
        "Research support only. No trade was placed or closed.",
    ])
