from __future__ import annotations

import logging
import time
from datetime import UTC, date, datetime
from typing import Iterable

import pandas as pd

import config
from src.backtest import run_backtest
from src.data_loader import load_price_data
from src.holdings import holdings_by_ticker, list_holdings
from src.indicators import calculate_selected_strategies
from src.market_conditions import CONDITION_COLUMNS, analyze_market_condition, evaluate_forward_returns, summarize_forward_returns
from src.signal_scoring import label_signal, score_signal
from src.storage import clear_daily_outputs, load_output_csv, save_dataframe, save_json
from src.universe import load_universe
from src.utils import ensure_directories, now_local, setup_logging
from src.validation import validate_ohlcv

logger = logging.getLogger(__name__)


SIGNAL_COLUMNS = [
    "ticker",
    "company_name",
    "region",
    "sector",
    "strategy",
    "latest_signal",
    "latest_signal_date",
    "latest_data_date",
    "signal_is_recent",
    "decision_label",
    "score",
    "current_price",
    "current_position",
    "num_completed_trades",
    "total_return",
    "buy_hold_return",
    "excess_return",
    "sharpe_ratio",
    "max_drawdown",
    "win_rate",
    "profit_factor",
    "open_position_only",
    "data_is_valid",
    "is_stale",
    "not_enough_history",
    "severe_drop",
    "data_quality_warnings",
    "serious_data_warning",
    "reliability_warning",
    "is_holding",
    "holding_quantity",
    "holding_average_price",
    "latest_signal_score",
    "trade_count_score",
    "return_score",
    "excess_return_score",
    "sharpe_score",
    "drawdown_score",
    "win_rate_score",
    "profit_factor_score",
    "data_quality_score",
    "holding_risk_score",
]

HOLDINGS_COLUMNS = [
    "ticker",
    "company_name",
    "market",
    "quantity",
    "average_price",
    "current_price",
    "unrealized_return",
    "latest_signal_by_strategy",
    "number_of_buy_signals",
    "number_of_sell_signals",
    "strongest_label",
    "alert_reason",
    "market_condition",
    "condition_score",
    "condition_risk_warning",
]


def _is_recent(date_text: str | None) -> bool:
    if not date_text:
        return False
    try:
        signal_date = date.fromisoformat(str(date_text)[:10])
    except ValueError:
        return False
    days_old = (now_local().date() - signal_date).days
    return 0 <= days_old <= config.RECENT_SIGNAL_DAYS


def _join_warnings(items: Iterable[str]) -> str:
    return "; ".join(str(item) for item in items if str(item).strip())


def _reliability_warning(metrics: dict, validation: dict) -> str:
    warnings: list[str] = []
    if validation.get("serious_warnings"):
        warnings.append(_join_warnings(validation["serious_warnings"]))
    if validation.get("not_enough_history"):
        warnings.append("not enough historical data")
    if metrics.get("num_completed_trades", 0) < config.MIN_COMPLETED_TRADES:
        warnings.append("completed trades below minimum")
    if metrics.get("open_position_only"):
        warnings.append("result is driven by open position only")
    if metrics.get("total_return", 0) <= 0:
        warnings.append("strategy total return is not positive")
    if metrics.get("sharpe_ratio", 0) <= 0:
        warnings.append("Sharpe ratio is not positive")
    if metrics.get("max_drawdown", 0) < config.MAX_DRAWDOWN_LIMIT:
        warnings.append("max drawdown exceeds configured limit")
    if metrics.get("excess_return", 0) < 0:
        warnings.append("underperformed buy-and-hold")
    return _join_warnings(dict.fromkeys(warnings))


def analyze_single_ticker(
    universe_row: dict,
    selected_strategies: list[str],
    holdings_map: dict[str, dict],
    use_cache: bool = True,
    refresh_data: bool = False,
    dry_run: bool = False,
    condition_rows: list[dict] | None = None,
    evaluation_rows: list[dict] | None = None,
) -> tuple[list[dict], list[str]]:
    ticker = str(universe_row["ticker"]).upper()
    warnings: list[str] = []
    rows: list[dict] = []
    try:
        price_data, loader_warnings = load_price_data(
            ticker,
            use_cache=use_cache,
            refresh_data=refresh_data,
            dry_run=dry_run,
        )
        warnings.extend(loader_warnings)
        validation = validate_ohlcv(price_data)
        if validation["serious_warnings"]:
            warnings.extend(f"{ticker}: {warning}" for warning in validation["serious_warnings"])
        strategy_frames = calculate_selected_strategies(
            price_data,
            selected_strategies,
            config.STRATEGY_PARAMS,
        )
        if config.ENABLE_OVERBOUGHT_OVERSOLD_ANALYSIS and condition_rows is not None:
            metadata = {"ticker": ticker, "company_name": universe_row.get("company_name", ""), "region": universe_row.get("region", "")}
            try:
                condition_rows.append(analyze_market_condition(price_data, metadata, _join_warnings(validation["serious_warnings"])))
                if evaluation_rows is not None:
                    evaluation_rows.extend(evaluate_forward_returns(price_data, metadata))
            except Exception as exc:
                warnings.append(f"{ticker}: market-condition analysis skipped: {exc}")
    except Exception as exc:
        message = f"{ticker}: analysis failed: {exc}"
        logger.exception(message)
        return rows, [message]

    holding = holdings_map.get(ticker)
    for strategy, strategy_frame in strategy_frames.items():
        try:
            metrics = run_backtest(strategy_frame)
            signal_is_recent = _is_recent(metrics.get("latest_signal_date"))
            row = {
                "ticker": ticker,
                "company_name": universe_row.get("company_name", ""),
                "region": universe_row.get("region", ""),
                "sector": universe_row.get("sector", ""),
                "strategy": strategy,
                **metrics,
                "latest_data_date": validation.get("latest_date"),
                "signal_is_recent": signal_is_recent,
                "data_is_valid": bool(validation["is_valid"]),
                "is_stale": bool(validation["is_stale"]),
                "not_enough_history": bool(validation["not_enough_history"]),
                "severe_drop": bool(validation["severe_drop"]),
                "data_quality_warnings": _join_warnings(validation["warnings"]),
                "serious_data_warning": bool(validation["serious_warnings"]),
                "reliability_warning": "",
                "is_holding": bool(holding),
                "holding_quantity": holding.get("quantity") if holding else "",
                "holding_average_price": holding.get("average_price") if holding else "",
            }
            row["reliability_warning"] = _reliability_warning(row, validation)
            score = score_signal(row, validation, holding)
            row.update(score)
            row["decision_label"] = label_signal(row, score, holding)
            rows.append(row)
        except Exception as exc:
            message = f"{ticker} {strategy}: strategy failed: {exc}"
            logger.exception(message)
            warnings.append(message)
    return rows, warnings


def build_holdings_alerts(signals_df: pd.DataFrame, holdings: list[dict], conditions_df: pd.DataFrame | None = None) -> pd.DataFrame:
    output_rows: list[dict] = []
    if not holdings:
        return pd.DataFrame(columns=HOLDINGS_COLUMNS)

    for holding in holdings:
        ticker = str(holding["ticker"]).upper()
        subset = signals_df[signals_df["ticker"] == ticker] if not signals_df.empty else pd.DataFrame()
        condition = pd.DataFrame() if conditions_df is None or conditions_df.empty else conditions_df[conditions_df["ticker"] == ticker]
        company_name = ""
        if subset.empty:
            output_rows.append(
                {
                    "ticker": ticker,
                    "company_name": company_name,
                    "market": holding["market"],
                    "quantity": holding["quantity"],
                    "average_price": holding["average_price"],
                    "current_price": "",
                    "unrealized_return": "",
                    "latest_signal_by_strategy": "",
                    "number_of_buy_signals": 0,
                    "number_of_sell_signals": 0,
                    "strongest_label": "Risk Alert",
                    "alert_reason": "No current signal data for held stock.",
                    "market_condition": "",
                    "condition_score": "",
                    "condition_risk_warning": "",
                }
            )
            continue

        company_name = str(subset["company_name"].dropna().iloc[-1])
        current_price = float(subset["current_price"].dropna().iloc[-1])
        average_price = float(holding["average_price"])
        unrealized = current_price / average_price - 1 if average_price else 0.0
        recent_subset = subset[subset["signal_is_recent"] == True]
        buy_count = int((recent_subset["latest_signal"] == "BUY").sum())
        sell_count = int((recent_subset["latest_signal"] == "SELL").sum())
        strategy_text = "; ".join(
            f"{row.strategy}:{row.latest_signal}" for row in subset.itertuples()
        )
        labels = set(str(label) for label in subset["decision_label"].tolist())
        risk_reasons = subset[
            (subset["decision_label"] == "Risk Alert")
            | (subset["serious_data_warning"] == True)
            | (subset["max_drawdown"] <= config.SEVERE_DRAWDOWN_LIMIT)
            | (subset["severe_drop"] == True)
        ]

        if sell_count:
            strongest = "Sell Alert"
            reason = f"{sell_count} strategies triggered SELL recently."
        elif not risk_reasons.empty or "Risk Alert" in labels:
            strongest = "Risk Alert"
            reason = "Risk condition detected for held stock."
        else:
            strongest = "Hold"
            reason = "No sell or risk alert found."

        condition_name = ""
        condition_score = ""
        condition_warning = ""
        if not condition.empty:
            condition_row = condition.iloc[-1]
            condition_name = str(condition_row["condition_classification"])
            condition_score = max(float(condition_row["oversold_score"]), float(condition_row["overbought_score"]))
            condition_warning = str(condition_row["risk_warnings"] or "")
            if condition_name == "OVERBOUGHT_REVERSAL_CONFIRMED":
                strongest, reason = "Risk Alert", "Held stock is overbought with bearish reversal confirmation; review risk."
            elif condition_name.startswith("STRONGLY_OVERSOLD") and condition_row["trend_context"] == "DOWNTREND_CONTINUATION":
                strongest, reason = "Risk Alert", "Held stock is oversold but remains in a strong downtrend."

        output_rows.append(
            {
                "ticker": ticker,
                "company_name": company_name,
                "market": holding["market"],
                "quantity": holding["quantity"],
                "average_price": average_price,
                "current_price": round(current_price, 4),
                "unrealized_return": round(unrealized, 4),
                "latest_signal_by_strategy": strategy_text,
                "number_of_buy_signals": buy_count,
                "number_of_sell_signals": sell_count,
                "strongest_label": strongest,
                "alert_reason": reason,
                "market_condition": condition_name,
                "condition_score": condition_score,
                "condition_risk_warning": condition_warning,
            }
        )

    return pd.DataFrame(output_rows, columns=HOLDINGS_COLUMNS)


def _replace_ticker_rows(existing: pd.DataFrame, new_rows: pd.DataFrame, ticker: str, columns: list[str]) -> pd.DataFrame:
    if not existing.empty and "ticker" in existing.columns:
        existing = existing[existing["ticker"].astype(str).str.upper() != ticker]
    combined = pd.concat([existing, new_rows], ignore_index=True)
    for column in columns:
        if column not in combined.columns:
            combined[column] = ""
    return combined[columns]


def analyze_new_holding(ticker: str, market: str) -> dict:
    """Fetch, analyze, and merge one holding without rerunning the full universe."""
    setup_logging()
    ensure_directories()
    clean_ticker = ticker.strip().upper()
    condition_rows: list[dict] = []
    rows, warnings = analyze_single_ticker(
        {"ticker": clean_ticker, "company_name": "", "region": market, "sector": ""},
        config.SELECTED_STRATEGIES,
        holdings_by_ticker(),
        use_cache=True,
        refresh_data=True,
        condition_rows=condition_rows,
    )
    if not rows:
        return {"ticker": clean_ticker, "success": False, "warnings": warnings}

    new_signals = pd.DataFrame(rows)
    signals = _replace_ticker_rows(load_output_csv("latest_signals.csv"), new_signals, clean_ticker, SIGNAL_COLUMNS)
    signals = signals.sort_values(["decision_label", "score"], ascending=[True, False])

    new_conditions = pd.DataFrame(condition_rows, columns=CONDITION_COLUMNS)
    conditions = _replace_ticker_rows(
        load_output_csv("overbought_oversold.csv"), new_conditions, clean_ticker, CONDITION_COLUMNS
    )
    if not conditions.empty:
        conditions = conditions.sort_values("condition_confidence", ascending=False)

    strong = signals[signals["decision_label"] == "Strong Buy"].sort_values("score", ascending=False)
    alerts = build_holdings_alerts(signals, list_holdings(), conditions)
    save_dataframe(signals, "latest_signals.csv")
    save_dataframe(strong, "strong_signals.csv")
    save_dataframe(conditions, "overbought_oversold.csv")
    save_dataframe(alerts, "holdings_alerts.csv")
    return {
        "ticker": clean_ticker,
        "success": True,
        "strategy_count": len(rows),
        "warnings": warnings,
    }


def include_holdings_in_universe(
    universe: pd.DataFrame, holdings: list[dict], selected_markets: list[str]
) -> pd.DataFrame:
    held_rows = pd.DataFrame(
        [
            {"ticker": row["ticker"], "company_name": "", "region": row["market"], "sector": ""}
            for row in holdings
            if row["market"] in selected_markets
        ]
    )
    if held_rows.empty:
        return universe
    return pd.concat([universe, held_rows], ignore_index=True).drop_duplicates("ticker").reset_index(drop=True)


def run_daily_analysis(
    markets: list[str] | None = None,
    strategies: list[str] | None = None,
    refresh_data: bool = False,
    use_cache: bool | None = None,
    top_n: int | None = None,
    send_telegram: bool = False,
    dry_run: bool = False,
) -> dict:
    setup_logging()
    ensure_directories()
    removed_outputs = clear_daily_outputs()
    started = datetime.now(UTC)
    started_monotonic = time.perf_counter()
    selected_markets = markets or config.REGIONS
    selected_strategies = strategies or config.SELECTED_STRATEGIES
    use_cache = config.USE_CACHE if use_cache is None else use_cache
    top_n = top_n or config.DEFAULT_TOP_N
    warning_rows: list[str] = []
    all_rows: list[dict] = []
    condition_rows: list[dict] = []
    evaluation_rows: list[dict] = []

    logger.info("Starting analysis for markets=%s strategies=%s", selected_markets, selected_strategies)
    universe = load_universe(selected_markets)
    holdings = list_holdings()
    holdings_map = holdings_by_ticker()

    universe = include_holdings_in_universe(universe, holdings, selected_markets)

    for universe_row in universe.to_dict("records"):
        rows, warnings = analyze_single_ticker(
            universe_row,
            selected_strategies,
            holdings_map,
            use_cache=use_cache,
            refresh_data=refresh_data,
            dry_run=dry_run,
            condition_rows=condition_rows,
            evaluation_rows=evaluation_rows,
        )
        all_rows.extend(rows)
        warning_rows.extend(warnings)

    signals_df = pd.DataFrame(all_rows)
    if signals_df.empty:
        signals_df = pd.DataFrame(columns=SIGNAL_COLUMNS)
    else:
        for column in SIGNAL_COLUMNS:
            if column not in signals_df.columns:
                signals_df[column] = ""
        signals_df = signals_df[SIGNAL_COLUMNS]
        signals_df = signals_df.sort_values(["decision_label", "score"], ascending=[True, False])

    strong_df = signals_df[signals_df["decision_label"] == "Strong Buy"].copy()
    if not strong_df.empty:
        strong_df = strong_df.sort_values("score", ascending=False)

    conditions_df = pd.DataFrame(condition_rows, columns=CONDITION_COLUMNS)
    if not conditions_df.empty:
        conditions_df = conditions_df.sort_values("condition_confidence", ascending=False)
    evaluation_df = summarize_forward_returns(pd.DataFrame(evaluation_rows))
    holdings_alerts_df = build_holdings_alerts(signals_df, holdings, conditions_df)

    latest_path = save_dataframe(signals_df, "latest_signals.csv")
    strong_path = save_dataframe(strong_df, "strong_signals.csv")
    holdings_path = save_dataframe(holdings_alerts_df, "holdings_alerts.csv")
    conditions_path = save_dataframe(conditions_df, "overbought_oversold.csv")
    evaluation_path = save_dataframe(evaluation_df, "market_condition_evaluation.csv")

    failed_tickers = sorted(
        {
            warning.split(":", 1)[0]
            for warning in warning_rows
            if "analysis failed" in warning or "download failed" in warning
        }
    )
    elapsed_seconds = round(time.perf_counter() - started_monotonic, 2)
    summary = {
        "run_started_utc": started.isoformat(timespec="seconds"),
        "run_finished_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "elapsed_seconds": elapsed_seconds,
        "markets_analyzed": selected_markets,
        "strategies_used": selected_strategies,
        "stocks_requested": int(len(universe)),
        "stocks_analyzed": int(signals_df["ticker"].nunique()) if not signals_df.empty else 0,
        "strong_buy_count": int(len(strong_df)),
        "holdings_alert_count": int((holdings_alerts_df["strongest_label"].isin(["Sell Alert", "Risk Alert"])).sum())
        if not holdings_alerts_df.empty
        else 0,
        "market_conditions": {
            "oversold_count": int(conditions_df["condition_classification"].str.contains("OVERSOLD", na=False).sum()),
            "overbought_count": int(conditions_df["condition_classification"].str.contains("OVERBOUGHT", na=False).sum()),
            "strong_or_extreme_count": int(conditions_df["condition_classification"].str.startswith("STRONGLY", na=False).sum()),
            "reversal_confirmed_count": int(conditions_df["condition_classification"].str.endswith("REVERSAL_CONFIRMED", na=False).sum()),
            "by_market": {market: conditions_df[conditions_df["region"] == market]["condition_classification"].value_counts().to_dict() for market in selected_markets},
        },
        "failed_tickers": failed_tickers,
        "warnings": warning_rows[:50],
        "dry_run": dry_run,
        "send_telegram_requested": send_telegram,
        "removed_daily_outputs": [str(path.name) for path in removed_outputs],
        "outputs": {
            "latest_signals": str(latest_path),
            "strong_signals": str(strong_path),
            "holdings_alerts": str(holdings_path),
            "overbought_oversold": str(conditions_path),
            "market_condition_evaluation": str(evaluation_path),
        },
        "disclaimer": "Research and paper-trading support only. No automatic trades were placed.",
    }

    if send_telegram:
        from src.telegram_bot import send_analysis_notifications

        summary["telegram_sent"] = send_analysis_notifications(
            summary,
            strong_df,
            holdings_alerts_df,
            warning_rows,
            top_n=top_n,
        )

    summary_path = save_json(summary, "run_summary.json")
    summary["outputs"]["run_summary"] = str(summary_path)
    logger.info("Analysis finished in %.2f seconds", elapsed_seconds)
    return summary
