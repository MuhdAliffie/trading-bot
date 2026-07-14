from __future__ import annotations

import re

import pandas as pd


TICKER_PATTERN = re.compile(r"^[A-Z0-9][A-Z0-9.\-^=]{0,19}$")


def normalize_requested_ticker(value: str) -> str:
    ticker = str(value or "").strip().upper()
    if not ticker or not TICKER_PATTERN.fullmatch(ticker):
        raise ValueError("Invalid ticker. Use a symbol such as AAPL or 1155.KL.")
    return ticker


def _text(value, fallback: str = "Unavailable") -> str:
    if value is None or pd.isna(value) or str(value).strip() == "":
        return fallback
    return str(value).strip()


def _number(value, digits: int = 2) -> str:
    try:
        if pd.isna(value):
            return "Unavailable"
        return f"{float(value):.{digits}f}"
    except (TypeError, ValueError):
        return "Unavailable"


def list_analysed_stocks(signals: pd.DataFrame) -> pd.DataFrame:
    columns = ["ticker", "company_name", "market", "latest_price", "main_signal", "signal_score"]
    if signals is None or signals.empty or "ticker" not in signals.columns:
        return pd.DataFrame(columns=columns)
    frame = signals.copy()
    frame["ticker"] = frame["ticker"].astype(str).str.strip().str.upper()
    frame["score_numeric"] = pd.to_numeric(frame.get("score"), errors="coerce").fillna(-1)
    best = frame.sort_values("score_numeric", ascending=False).drop_duplicates("ticker")
    output = pd.DataFrame({
        "ticker": best["ticker"],
        "company_name": best.get("company_name", ""),
        "market": best.get("region", ""),
        "latest_price": best.get("current_price", pd.NA),
        "main_signal": best.apply(
            lambda row: f"{_text(row.get('decision_label'))} | {_text(row.get('strategy'))}: {_text(row.get('latest_signal'))}", axis=1
        ),
        "signal_score": best["score_numeric"].where(best["score_numeric"] >= 0, pd.NA),
    })
    return output.sort_values(["market", "ticker"]).reset_index(drop=True)[columns]


def filter_analysed_stocks(stocks: pd.DataFrame, market: str | None = None) -> pd.DataFrame:
    if stocks.empty or not market:
        return stocks.copy()
    aliases = {"US": "US", "USA": "US", "MALAYSIA": "Malaysia", "MY": "Malaysia"}
    normalized = aliases.get(str(market).strip().upper())
    if normalized is None:
        raise ValueError("Market must be Malaysia or US.")
    return stocks[stocks["market"].astype(str).str.casefold() == normalized.casefold()].reset_index(drop=True)


def get_stock_analysis(signals: pd.DataFrame, conditions: pd.DataFrame, ticker_input: str) -> dict | None:
    ticker = normalize_requested_ticker(ticker_input)
    if signals is None or signals.empty or "ticker" not in signals.columns:
        return None
    ticker_values = signals["ticker"].astype(str).str.strip().str.upper()
    rows = signals[ticker_values == ticker].copy()
    if rows.empty:
        return None
    rows["score_numeric"] = pd.to_numeric(rows.get("score"), errors="coerce").fillna(-1)
    rows = rows.sort_values("score_numeric", ascending=False)
    main = rows.iloc[0]
    condition = None
    if conditions is not None and not conditions.empty and "ticker" in conditions.columns:
        condition_rows = conditions[conditions["ticker"].astype(str).str.strip().str.upper() == ticker]
        if not condition_rows.empty:
            condition = condition_rows.iloc[0]
    warnings: list[str] = []
    for column in ("data_quality_warnings", "reliability_warning"):
        if column in rows:
            warnings.extend(_text(value, "") for value in rows[column] if _text(value, ""))
    if condition is not None and _text(condition.get("risk_warnings"), ""):
        warnings.append(_text(condition.get("risk_warnings"), ""))
    strategies = []
    for row in rows.to_dict("records"):
        reason = _text(row.get("reliability_warning"), "") or (
            f"Latest {row.get('strategy', 'strategy')} state is {_text(row.get('latest_signal'))}; "
            f"the saved performance and data-quality components produced score {_number(row.get('score'))}."
        )
        strategies.append({
            "strategy": _text(row.get("strategy")), "signal": _text(row.get("latest_signal")),
            "decision": _text(row.get("decision_label")), "score": row.get("score"),
            "signal_date": _text(row.get("latest_signal_date")), "reason": reason,
        })
    analysis_date = condition.get("analysis_date") if condition is not None else main.get("latest_data_date")
    return {
        "ticker": ticker, "company_name": _text(main.get("company_name")), "market": _text(main.get("region")),
        "latest_price": main.get("current_price"), "analysis_date": _text(analysis_date),
        "overall_signal": _text(main.get("decision_label")), "signal_score": main.get("score"),
        "main_strategy": _text(main.get("strategy")), "main_strategy_signal": _text(main.get("latest_signal")),
        "strategies": strategies, "condition": condition.to_dict() if condition is not None else None,
        "risk_warnings": list(dict.fromkeys(warnings)),
    }


def format_analysed_stocks(stocks: pd.DataFrame, limit: int | None = None) -> str:
    if stocks.empty:
        return "No saved analysis found. Run an analysis first."
    shown = stocks if limit is None else stocks.head(limit)
    lines = [f"Analysed stocks ({len(stocks)})", "Ticker | Company | Market | Price | Main signal | Score"]
    for row in shown.itertuples():
        lines.append(f"{row.ticker} | {_text(row.company_name)} | {_text(row.market)} | {_number(row.latest_price, 4)} | {row.main_signal} | {_number(row.signal_score)}")
    if len(shown) < len(stocks):
        lines.append(f"...and {len(stocks) - len(shown)} more. Use the CLI for the complete list.")
    return "\n".join(lines)


def format_stock_analysis(detail: dict) -> str:
    lines = [
        f"{detail['company_name']} ({detail['ticker']})", f"Market: {detail['market']}",
        f"Latest price: {_number(detail['latest_price'], 4)}", f"Analysis date: {detail['analysis_date']}",
        f"Overall signal: {detail['overall_signal']} | Score: {_number(detail['signal_score'])}",
        f"Main strategy: {detail['main_strategy']} ({detail['main_strategy_signal']})", "", "Strategy results:",
    ]
    for strategy in detail["strategies"]:
        lines.append(f"- {strategy['strategy']}: {strategy['signal']} | {strategy['decision']} | Score {_number(strategy['score'])} | Trigger {strategy['signal_date']}")
        lines.append(f"  Why: {strategy['reason']}")
    condition = detail.get("condition")
    lines.extend(["", "Market condition:"])
    if condition:
        lines.extend([
            f"- {_text(condition.get('condition_classification'))} | Context: {_text(condition.get('trend_context'))}",
            f"- Oversold {_number(condition.get('oversold_score'))} | Overbought {_number(condition.get('overbought_score'))} | Confidence {_number(condition.get('condition_confidence'))}",
            f"- RSI {_number(condition.get('rsi'))} | Stoch {_number(condition.get('stoch_k'))}/{_number(condition.get('stoch_d'))} | Williams %R {_number(condition.get('williams_r'))} | BB %B {_number(condition.get('bollinger_percent_b'), 3)} | MFI {_number(condition.get('mfi'))}",
            f"- Confirmation: {_text(condition.get('confirmation_events'), 'None')}",
            f"- Why: {_text(condition.get('rationale'))}",
        ])
    else:
        lines.append("- Overbought/oversold output is unavailable for this stock.")
    lines.extend(["", "Risk warnings:"])
    lines.extend(f"- {warning}" for warning in detail["risk_warnings"])
    if not detail["risk_warnings"]:
        lines.append("- None saved.")
    return "\n".join(lines)
