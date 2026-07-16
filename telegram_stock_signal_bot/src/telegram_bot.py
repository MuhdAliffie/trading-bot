from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
from pathlib import Path

import pandas as pd
import requests

import config
from src.analysis_browser import filter_analysed_stocks, format_analysed_stocks, format_stock_analysis, get_stock_analysis, list_analysed_stocks, normalize_requested_ticker
from src.holdings import add_holding, clear_holdings, list_holdings, remove_holding, update_holding
from src.storage import load_output_csv
from src.trade_status import analyze_trade_statuses, format_trade_status

logger = logging.getLogger(__name__)

MAX_TELEGRAM_LENGTH = 3500
BOT_LOCK_PATH = config.STATE_DIR / "telegram_bot.lock"

HELP_SECTIONS = [
    (
        "VIEW SIGNALS",
        [
            ("/strongbuy", "Best buy candidates (Malaysia + US)"),
            ("/strongbuymy", "Best Malaysia buy candidates"),
            ("/strongbuyus", "Best US buy candidates"),
            ("/signals", "All current signals (Malaysia + US)"),
            ("/signalsmy", "Malaysia signals only"),
            ("/signalsus", "US signals only"),
            ("/sellalerts", "Sell and risk alerts for your holdings"),
            ("/tradestatus [TICKER]", "Explain the present status of saved trades"),
            ("/analysedstocks [Malaysia|US]", "Choose a company from the latest saved run"),
            ("/stockanalysis TICKER", "Show full saved details for one stock"),
            ("/oversold", "Oversold conditions; confirmation shown separately"),
            ("/oversoldmy", "Malaysia oversold conditions"),
            ("/oversoldus", "US oversold conditions"),
            ("/overbought", "Overbought conditions; confirmation shown separately"),
            ("/overboughtmy", "Malaysia overbought conditions"),
            ("/overboughtus", "US overbought conditions"),
        ],
    ),
    (
        "MANAGE HOLDINGS",
        [
            ("/holdings", "View your saved holdings"),
            ("/addholding TICKER MARKET QTY PRICE", "Add or replace a holding"),
            ("/updateholding TICKER QTY PRICE", "Change a holding"),
            ("/removeholding TICKER", "Remove one holding"),
            ("/clearholdings", "Remove all holdings"),
        ],
    ),
    (
        "RUN & CHECK",
        [
            ("/analyze", "Run a fresh analysis now"),
            ("/status", "Check the latest analysis run"),
            ("/updateuniverse", "Refresh the top 100 stocks per market"),
        ],
    ),
    (
        "HELP",
        [
            ("/readguide", "Understand scores, labels, dates, and reasons"),
            ("/analysismethod", "See how stocks are analyzed"),
            ("/help", "Show this command list"),
        ],
    ),
]

HELP_COMMANDS = [command for _, commands in HELP_SECTIONS for command in commands]

MARKET_TITLES = {
    "Malaysia": "Malaysia",
    "US": "US",
}


async def telegram_error_handler(update, context) -> None:
    """Log polling/network interruptions without crashing or dumping a traceback."""
    from telegram.error import NetworkError, TimedOut

    error = context.error
    if isinstance(error, (NetworkError, TimedOut)):
        logger.warning("Telegram connection interrupted; polling will retry: %s", error)
        return

    logger.error(
        "Unexpected error while processing a Telegram update",
        exc_info=(type(error), error, error.__traceback__),
    )


def _pid_exists(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        try:
            import ctypes

            process_query_limited_information = 0x1000
            handle = ctypes.windll.kernel32.OpenProcess(
                process_query_limited_information, False, pid
            )
            if handle:
                ctypes.windll.kernel32.CloseHandle(handle)
                return True
            return False
        except Exception:
            return False
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


@contextlib.contextmanager
def _bot_process_lock():
    config.STATE_DIR.mkdir(parents=True, exist_ok=True)
    if BOT_LOCK_PATH.exists():
        try:
            existing_pid = int(BOT_LOCK_PATH.read_text(encoding="utf-8").strip())
        except ValueError:
            existing_pid = 0
        if _pid_exists(existing_pid):
            print(
                "Telegram bot is already running "
                f"(PID {existing_pid}). Stop that process before starting another one."
            )
            yield False
            return
        BOT_LOCK_PATH.unlink(missing_ok=True)

    handle = os.open(BOT_LOCK_PATH, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    try:
        os.write(handle, str(os.getpid()).encode("utf-8"))
        os.close(handle)
        handle = -1
        yield True
    finally:
        if handle != -1:
            os.close(handle)
        BOT_LOCK_PATH.unlink(missing_ok=True)


def _trim_message(text: str) -> str:
    if len(text) <= MAX_TELEGRAM_LENGTH:
        return text
    return text[: MAX_TELEGRAM_LENGTH - 80].rstrip() + "\n\nMessage shortened. Full CSV is saved locally."


def _format_elapsed(seconds: float | int) -> str:
    seconds = int(seconds)
    minutes, remaining = divmod(seconds, 60)
    if minutes:
        return f"{minutes} min {remaining} sec"
    return f"{remaining} sec"


def _display_company(row) -> str:
    company_name = str(getattr(row, "company_name", "") or "").strip()
    ticker = str(getattr(row, "ticker", "") or "").strip()
    if company_name and ticker:
        return f"{company_name} ({ticker})"
    return company_name or ticker


def _text_value(value) -> str:
    if pd.isna(value):
        return ""
    return str(value).strip()


def _bool_value(value) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "y", "on"}


def _float_value(value, default: float = 0.0) -> float:
    if pd.isna(value):
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _format_signal_rows(df: pd.DataFrame, title: str, top_n: int) -> str:
    lines = [title]
    if df.empty:
        lines.append("None.")
        return "\n".join(lines)
    for index, row in enumerate(df.head(top_n).itertuples(), start=1):
        trigger_date = str(getattr(row, "latest_signal_date", "") or "")
        data_date = str(getattr(row, "latest_data_date", "") or "")
        date_text = f"Trigger: {trigger_date or 'none'}"
        if data_date:
            date_text += f" | Data: {data_date}"
        lines.append(
            f"{index}. {_display_company(row)} | {row.strategy} | Score {row.score:.0f} | {date_text}"
        )
    if len(df) > top_n:
        lines.append(f"...and {len(df) - top_n} more saved locally.")
    return "\n".join(lines)


def _filter_by_market(df: pd.DataFrame, market: str | None) -> pd.DataFrame:
    if market is None or df.empty:
        return df
    if "region" not in df.columns:
        return df.iloc[0:0].copy()
    return df[df["region"].astype(str).str.casefold() == market.casefold()].copy()


def _market_title(market: str | None, base_title: str) -> str:
    if market is None:
        return base_title
    return f"{MARKET_TITLES.get(market, market)} {base_title}"


def build_signals_message(frame: pd.DataFrame, market: str | None = None, top_n: int = 10) -> str:
    if frame.empty:
        return "No latest signal file found. Run /analyze first."
    frame = _filter_by_market(frame, market)
    actionable_labels = ["Strong Buy", "Watch", "Sell Alert", "Risk Alert"]
    actionable = frame[frame["decision_label"].isin(actionable_labels)].copy()
    if actionable.empty:
        market_text = f" {MARKET_TITLES.get(market, market)}" if market else ""
        return (
            f"No recent actionable{market_text} signals found. "
            "Run /strongbuy or check outputs/latest_signals.csv for all rows."
        )
    actionable = actionable.sort_values("score", ascending=False).head(top_n)
    return _format_signal_rows(
        actionable,
        _market_title(market, "Latest Actionable Signals"),
        top_n,
    )


def _strongbuy_blockers(row) -> str:
    blockers: list[str] = []
    warning = _text_value(getattr(row, "reliability_warning", ""))
    if warning:
        blockers.extend(part.strip() for part in warning.split(";") if part.strip())

    if _text_value(getattr(row, "latest_signal", "")) != "BUY":
        blockers.append("latest signal is not BUY")
    if not _bool_value(getattr(row, "signal_is_recent", False)):
        blockers.append("BUY signal is not recent")
    if _float_value(getattr(row, "score", 0)) < 70:
        blockers.append("score below 70")
    if _float_value(getattr(row, "num_completed_trades", 0)) < config.MIN_COMPLETED_TRADES:
        blockers.append("completed trades below minimum")
    if _float_value(getattr(row, "total_return", 0)) <= 0:
        blockers.append("strategy total return is not positive")
    if _float_value(getattr(row, "sharpe_ratio", 0)) <= 0:
        blockers.append("Sharpe ratio is not positive")
    if _float_value(getattr(row, "max_drawdown", 0)) < config.MAX_DRAWDOWN_LIMIT:
        blockers.append("max drawdown exceeds configured limit")
    if _bool_value(getattr(row, "serious_data_warning", False)):
        blockers.append("serious data warning")
    if _bool_value(getattr(row, "is_stale", False)):
        blockers.append("price data is stale")
    if _bool_value(getattr(row, "not_enough_history", False)):
        blockers.append("not enough historical data")
    if _bool_value(getattr(row, "open_position_only", False)):
        blockers.append("result is driven by open position only")

    unique = list(dict.fromkeys(blockers))
    if not unique:
        return "did not meet all Strong Buy filters"
    return "; ".join(unique[:2])


def _format_near_miss_rows(df: pd.DataFrame, title: str, top_n: int) -> str:
    lines = [title]
    if df.empty:
        lines.append("None. Run /analyze to refresh signals.")
        return "\n".join(lines)

    for index, row in enumerate(df.head(top_n).itertuples(), start=1):
        trigger_date = _text_value(getattr(row, "latest_signal_date", ""))
        date_text = f"Trigger: {trigger_date or 'none'}"
        lines.append(
            f"{index}. {_display_company(row)} | {row.strategy} | Score {row.score:.0f} | "
            f"{date_text} | Reason: {_strongbuy_blockers(row)}"
        )
    if len(df) > top_n:
        lines.append(f"...and {len(df) - top_n} more saved locally.")
    return "\n".join(lines)


def _strongbuy_fallback_candidates(latest_frame: pd.DataFrame, market: str | None) -> pd.DataFrame:
    latest_frame = _filter_by_market(latest_frame, market)
    if latest_frame.empty:
        return latest_frame

    candidates = latest_frame[
        latest_frame["decision_label"].eq("Watch")
        & latest_frame["latest_signal"].eq("BUY")
    ].copy()
    if candidates.empty:
        candidates = latest_frame[latest_frame["decision_label"].eq("Watch")].copy()
    if candidates.empty:
        candidates = latest_frame[
            latest_frame["decision_label"].eq("Insufficient Evidence")
            & latest_frame["latest_signal"].eq("BUY")
        ].copy()
    if candidates.empty:
        return candidates

    candidates["signal_recent_rank"] = candidates["signal_is_recent"].apply(lambda value: 1 if _bool_value(value) else 0)
    candidates = candidates.sort_values(
        ["signal_recent_rank", "score"],
        ascending=[False, False],
    )
    return candidates.drop(columns=["signal_recent_rank"])


def build_strongbuy_message(
    frame: pd.DataFrame,
    market: str | None = None,
    top_n: int = 10,
    latest_frame: pd.DataFrame | None = None,
) -> str:
    frame = _filter_by_market(frame, market)
    title = _market_title(market, "Strong Buy Candidates")
    if not frame.empty:
        return _format_signal_rows(frame, title, top_n)

    if latest_frame is None or latest_frame.empty:
        return "\n".join([title, "None. Run /analyze to refresh signals."])

    candidates = _strongbuy_fallback_candidates(latest_frame, market)
    fallback_title = _market_title(market, "No Strong Buy. Top Watch Candidates")
    return _format_near_miss_rows(candidates, fallback_title, top_n)


def format_universe_refresh_message(counts: dict, requested_count: int) -> str:
    malaysia_count = counts.get("Malaysia", 0)
    us_count = counts.get("US", 0)
    lines = [
        "Universe list updated.",
        f"Requested: top {requested_count} stocks per market.",
        f"Malaysia saved: {malaysia_count}",
        f"US saved: {us_count}",
        "",
        "Run /analyze to generate fresh signals from the updated universe.",
    ]
    sources = counts.get("sources") or {}
    if sources:
        lines.extend(
            [
                "",
                "Sources:",
                f"Malaysia: {sources.get('Malaysia', 'unknown')}",
                f"US: {sources.get('US', 'unknown')}",
            ]
        )
    return "\n".join(lines)


def _format_holdings_alerts(alerts_df: pd.DataFrame, top_n: int) -> str:
    lines = ["Sell / Risk Alerts For Holdings"]
    if alerts_df.empty:
        lines.append("None.")
        return "\n".join(lines)
    alert_rows = alerts_df[alerts_df["strongest_label"].isin(["Sell Alert", "Risk Alert"])]
    if alert_rows.empty:
        lines.append("None.")
        return "\n".join(lines)
    for index, row in enumerate(alert_rows.head(top_n).itertuples(), start=1):
        unrealized = ""
        if row.unrealized_return != "":
            unrealized = f" | Unrealized: {float(row.unrealized_return):.1%}"
        lines.append(
            f"{index}. {_display_company(row)} | {row.strongest_label}: {row.alert_reason}{unrealized}"
        )
    if len(alert_rows) > top_n:
        lines.append(f"...and {len(alert_rows) - top_n} more saved locally.")
    return "\n".join(lines)


def format_analysis_messages(
    summary: dict,
    strong_df: pd.DataFrame,
    alerts_df: pd.DataFrame,
    warning_rows: list[str],
    top_n: int = 10,
) -> list[str]:
    latest_df = load_output_csv("latest_signals.csv")
    watch_df = pd.DataFrame()
    if not latest_df.empty:
        watch_df = latest_df[latest_df["decision_label"] == "Watch"].sort_values("score", ascending=False)

    header = "\n".join(
        [
            "Daily Stock Signal Summary",
            "",
            f"Markets analyzed: {', '.join(summary.get('markets_analyzed', []))}",
            f"Stocks analyzed: {summary.get('stocks_analyzed', 0)} of {summary.get('stocks_requested', 0)}",
            f"Strategies used: {', '.join(summary.get('strategies_used', []))}",
            f"Run time: {_format_elapsed(summary.get('elapsed_seconds', 0))}",
            f"Dry run: {summary.get('dry_run', False)}",
        ]
    )
    messages = [header]
    messages.append(_format_holdings_alerts(alerts_df, top_n))
    if strong_df.empty:
        messages.append(_format_signal_rows(watch_df, "Watchlist Candidates", top_n))
    else:
        messages.append(_format_signal_rows(strong_df, "Strong Buy Candidates", top_n))

    if warning_rows:
        warning_text = "\n".join([f"- {warning}" for warning in warning_rows[:10]])
        messages.append("Data Quality / Download Issues\n" + warning_text)

    messages.append(
        "No automatic trades were placed. Review manually with your broker before trading."
    )
    return [_trim_message(message) for message in messages]


def send_telegram_message(text: str, token: str | None = None, chat_id: str | None = None) -> bool:
    token = token if token is not None else config.TELEGRAM_BOT_TOKEN
    chat_id = chat_id if chat_id is not None else config.TELEGRAM_CHAT_ID
    if not token or not chat_id:
        logger.warning("Telegram token/chat ID is not configured.")
        return False
    response = requests.post(
        f"https://api.telegram.org/bot{token}/sendMessage",
        json={"chat_id": chat_id, "text": _trim_message(text)},
        timeout=20,
    )
    if not response.ok:
        logger.error("Telegram send failed: %s", response.text)
        return False
    return True


def send_analysis_notifications(
    summary: dict,
    strong_df: pd.DataFrame,
    alerts_df: pd.DataFrame,
    warning_rows: list[str],
    top_n: int = 10,
) -> bool:
    messages = format_analysis_messages(summary, strong_df, alerts_df, warning_rows, top_n=top_n)
    sent_any = False
    for message in messages:
        sent_any = send_telegram_message(message) or sent_any
    return sent_any


def _holdings_text() -> str:
    holdings = list_holdings()
    if not holdings:
        return "No holdings saved."
    lines = ["Current holdings:"]
    for row in holdings:
        lines.append(f"{row['ticker']} | {row['market']} | Qty {row['quantity']} | Avg {row['average_price']}")
    return "\n".join(lines)


async def _reply(update, text: str) -> None:
    await update.message.reply_text(_trim_message(text))


async def _reply_long(update, text: str) -> None:
    """Send complete line-oriented output across multiple Telegram messages."""
    await _reply_long_message(update.message, text)


async def _reply_long_message(message, text: str) -> None:
    chunks: list[str] = []
    current: list[str] = []
    length = 0
    for line in text.splitlines():
        addition = len(line) + (1 if current else 0)
        if current and length + addition > MAX_TELEGRAM_LENGTH:
            chunks.append("\n".join(current))
            current, length = [], 0
        current.append(line[:MAX_TELEGRAM_LENGTH])
        length += len(current[-1]) + (1 if len(current) > 1 else 0)
    if current:
        chunks.append("\n".join(current))
    for chunk in chunks or [""]:
        await message.reply_text(chunk)


async def start_command(update, context) -> None:
    await _reply(update, help_text())


async def unknown_command(update, context) -> None:
    command = (update.message.text or "").split(maxsplit=1)[0]
    await _reply(update, f"Unknown command: {command}\nUse /help to see the available commands.")


async def holdings_command(update, context) -> None:
    await _reply(update, _holdings_text())


async def addholding_command(update, context) -> None:
    if len(context.args) < 4:
        await _reply(update, "Usage: /addholding TICKER MARKET QTY AVG_PRICE\nExample: /addholding 2488.KL Malaysia 20 4.81")
        return
    ticker, market, qty, avg = context.args[:4]
    if market.casefold() not in {region.casefold() for region in config.REGIONS}:
        await _reply(update, f"Invalid market '{market}'. Use Malaysia or US.\nUse the ticker, not a company name. Example: /addholding 2488.KL Malaysia 20 4.81")
        return
    market = next(region for region in config.REGIONS if region.casefold() == market.casefold())
    try:
        clean_ticker = normalize_requested_ticker(ticker)
        quantity = float(qty)
        average_price = float(avg)
    except ValueError:
        await _reply(update, "Invalid ticker, quantity, or price. Example: /addholding 2488.KL Malaysia 20 4.81")
        return
    if quantity <= 0 or average_price <= 0:
        await _reply(update, "Quantity and average price must be greater than zero.")
        return
    add_holding(clean_ticker, market, quantity, average_price)
    await _reply(
        update,
        f"Added holding: {clean_ticker} | {market} | Qty {quantity:g} | Avg {average_price:g}\n"
        "Fetching market data and analyzing it now...",
    )
    try:
        from src.signal_engine import analyze_new_holding

        result = await asyncio.to_thread(analyze_new_holding, clean_ticker, market)
    except Exception as exc:
        logger.exception("Immediate holding analysis failed for %s", clean_ticker)
        await _reply(update, f"The holding was saved, but analysis failed: {exc}\nTry /analyze later.")
        return
    if not result["success"]:
        warning = result["warnings"][0] if result["warnings"] else "No market data was returned."
        await _reply(update, f"The holding was saved, but {clean_ticker} could not be analyzed.\n{warning}")
        return

    detail = get_stock_analysis(
        load_output_csv("latest_signals.csv"),
        load_output_csv("overbought_oversold.csv"),
        clean_ticker,
    )
    if detail is None:
        await _reply(update, f"Analysis finished for {clean_ticker} across {result['strategy_count']} strategies.")
        return
    await _reply_long(update, "Analysis finished for your new holding.\n\n" + format_stock_analysis(detail))


async def removeholding_command(update, context) -> None:
    if not context.args:
        await _reply(update, "Usage: /removeholding TICKER")
        return
    removed = remove_holding(context.args[0])
    await _reply(update, "Removed." if removed else "Holding not found.")


async def updateholding_command(update, context) -> None:
    if len(context.args) < 3:
        await _reply(update, "Usage: /updateholding TICKER QTY AVG_PRICE")
        return
    ticker, qty, avg = context.args[:3]
    updated = update_holding(ticker, float(qty), float(avg))
    await _reply(update, "Updated." if updated else "Holding not found.")


async def clearholdings_command(update, context) -> None:
    clear_holdings()
    await _reply(update, "All holdings cleared.")


async def signals_command(update, context) -> None:
    frame = load_output_csv("latest_signals.csv")
    await _reply(update, build_signals_message(frame))


async def analysedstocks_command(update, context) -> None:
    stocks = list_analysed_stocks(load_output_csv("latest_signals.csv"))
    if stocks.empty:
        await _reply(update, "No saved analysis found. Run /analyze first.")
        return
    market = context.args[0] if context.args else None
    try:
        filtered = filter_analysed_stocks(stocks, market)
    except ValueError as exc:
        await _reply(update, f"{exc}\nUsage: /analysedstocks Malaysia or /analysedstocks US")
        return
    if filtered.empty:
        available = ", ".join(sorted(stocks["market"].dropna().astype(str).unique()))
        await _reply(update, f"No {market} stocks exist in the latest saved run. Available markets: {available}. Run /analyze for both markets to refresh them.")
        return
    await _send_stock_chooser(update.message, filtered, 0)


async def _send_stock_chooser(message, stocks: pd.DataFrame, page: int, edit: bool = False) -> None:
    from telegram import InlineKeyboardButton, InlineKeyboardMarkup

    page_size = 12
    page_count = max(1, (len(stocks) + page_size - 1) // page_size)
    page = max(0, min(page, page_count - 1))
    subset = stocks.iloc[page * page_size:(page + 1) * page_size]
    buttons = [[InlineKeyboardButton(f"{row.ticker} — {row.company_name}", callback_data=f"stockanalysis:{row.ticker}")] for row in subset.itertuples()]
    market_key = "ALL" if stocks["market"].nunique() > 1 else str(stocks["market"].iloc[0]).upper()
    navigation = []
    if page > 0:
        navigation.append(InlineKeyboardButton("◀ Previous", callback_data=f"stockpage:{market_key}:{page - 1}"))
    if page + 1 < page_count:
        navigation.append(InlineKeyboardButton("Next ▶", callback_data=f"stockpage:{market_key}:{page + 1}"))
    if navigation:
        buttons.append(navigation)
    markets = ", ".join(sorted(stocks["market"].dropna().astype(str).unique()))
    text = f"Choose a company ({len(stocks)} stocks; {markets})\nPage {page + 1} of {page_count}\n\nFilter with /analysedstocks Malaysia or /analysedstocks US."
    markup = InlineKeyboardMarkup(buttons)
    if edit:
        await message.edit_text(text, reply_markup=markup)
    else:
        await message.reply_text(text, reply_markup=markup)


async def analysedstocks_callback(update, context) -> None:
    query = update.callback_query
    await query.answer()
    data = str(query.data or "")
    signals = load_output_csv("latest_signals.csv")
    stocks = list_analysed_stocks(signals)
    if data.startswith("stockpage:"):
        _, market, page_text = data.split(":", 2)
        filtered = stocks if market == "ALL" else filter_analysed_stocks(stocks, market)
        await _send_stock_chooser(query.message, filtered, int(page_text), edit=True)
        return
    if data.startswith("stockanalysis:"):
        ticker = data.split(":", 1)[1]
        detail = get_stock_analysis(signals, load_output_csv("overbought_oversold.csv"), ticker)
        if detail is None:
            await query.message.reply_text(f"Ticker {ticker} is no longer present in the latest saved analysis.")
            return
        await _reply_long_message(query.message, format_stock_analysis(detail))


async def stockanalysis_command(update, context) -> None:
    if not context.args:
        await _reply(update, "Usage: /stockanalysis TICKER (example: /stockanalysis AAPL)")
        return
    try:
        ticker = normalize_requested_ticker(context.args[0])
    except ValueError as exc:
        await _reply(update, str(exc))
        return
    signals = load_output_csv("latest_signals.csv")
    if signals.empty:
        await _reply(update, "No saved analysis found. Run /analyze first.")
        return
    detail = get_stock_analysis(signals, load_output_csv("overbought_oversold.csv"), ticker)
    if detail is None:
        await _reply(update, f"Ticker {ticker} was not analysed in the latest run. Use /analysedstocks to view available tickers.")
        return
    await _reply_long(update, format_stock_analysis(detail))


async def signals_my_command(update, context) -> None:
    frame = load_output_csv("latest_signals.csv")
    await _reply(update, build_signals_message(frame, "Malaysia"))


async def signals_us_command(update, context) -> None:
    frame = load_output_csv("latest_signals.csv")
    await _reply(update, build_signals_message(frame, "US"))


async def strongbuy_command(update, context) -> None:
    frame = load_output_csv("strong_signals.csv")
    latest_frame = load_output_csv("latest_signals.csv")
    await _reply(update, build_strongbuy_message(frame, latest_frame=latest_frame))


async def strongbuy_my_command(update, context) -> None:
    frame = load_output_csv("strong_signals.csv")
    latest_frame = load_output_csv("latest_signals.csv")
    await _reply(update, build_strongbuy_message(frame, "Malaysia", latest_frame=latest_frame))


async def strongbuy_us_command(update, context) -> None:
    frame = load_output_csv("strong_signals.csv")
    latest_frame = load_output_csv("latest_signals.csv")
    await _reply(update, build_strongbuy_message(frame, "US", latest_frame=latest_frame))


async def sellalerts_command(update, context) -> None:
    frame = load_output_csv("holdings_alerts.csv")
    await _reply(update, _format_holdings_alerts(frame, 10))


async def tradestatus_command(update, context) -> None:
    ticker = context.args[0] if context.args else None
    holdings = list_holdings()
    signals = load_output_csv("latest_signals.csv")
    conditions = load_output_csv("overbought_oversold.csv")
    if not holdings:
        await _reply(update, "No holdings saved. Add one with /addholding TICKER MARKET QTY PRICE.")
        return
    try:
        reports = analyze_trade_statuses(
            holdings, signals, conditions, ticker,
        )
    except ValueError as exc:
        await _reply(update, str(exc))
        return
    if not reports:
        await _reply(update, f"Ticker {ticker.strip().upper()} is not in your saved holdings. Use /holdings to view them.")
        return
    body = "\n\n".join(format_trade_status(report) for report in reports)
    await _reply_long(update, body)


def build_market_conditions_message(frame: pd.DataFrame, state: str, market: str | None = None, top_n: int = 10) -> str:
    title = f"{market + ' ' if market else ''}{state.title()} Conditions"
    if frame.empty:
        return f"{title}\nNo saved results. Run /analyze first."
    filtered = frame[frame["condition_classification"].str.contains(state.upper(), na=False)]
    if market:
        filtered = filtered[filtered["region"] == market]
    score_column = f"{state.lower()}_score"
    filtered = filtered.sort_values(score_column, ascending=False)
    if filtered.empty:
        return f"{title}\nNone found in the latest analysis."
    lines = [title, "Condition alone is not a BUY or SELL signal."]
    for row in filtered.head(top_n).itertuples():
        confirmed = "Yes" if str(row.condition_classification).endswith("REVERSAL_CONFIRMED") else "No"
        indicators = f"RSI {_float_value(row.rsi):.1f} | Stoch {_float_value(row.stoch_k):.1f}/{_float_value(row.stoch_d):.1f} | BB %B {_float_value(row.bollinger_percent_b):.2f}"
        lines.extend([
            "",
            f"{_display_company(row)} | {str(row.condition_classification).replace('_', ' ')}",
            f"{state.title()}: {_float_value(getattr(row, score_column)):.0f}/100 | Confidence: {_float_value(row.condition_confidence):.0f}/100",
            indicators,
            f"Context: {str(row.trend_context).replace('_', ' ').title()} | Reversal confirmed: {confirmed}",
            f"Why: {row.rationale}",
        ])
        if str(row.risk_warnings or ""):
            lines.append(f"Warning: {row.risk_warnings}")
    return _trim_message("\n".join(lines))


async def _market_conditions_command(update, state: str, market: str | None = None) -> None:
    await _reply(update, build_market_conditions_message(load_output_csv("overbought_oversold.csv"), state, market))


async def oversold_command(update, context) -> None:
    await _market_conditions_command(update, "oversold")


async def oversold_my_command(update, context) -> None:
    await _market_conditions_command(update, "oversold", "Malaysia")


async def oversold_us_command(update, context) -> None:
    await _market_conditions_command(update, "oversold", "US")


async def overbought_command(update, context) -> None:
    await _market_conditions_command(update, "overbought")


async def overbought_my_command(update, context) -> None:
    await _market_conditions_command(update, "overbought", "Malaysia")


async def overbought_us_command(update, context) -> None:
    await _market_conditions_command(update, "overbought", "US")


def readguide_text() -> str:
    return "\n".join(
        [
            "How To Read Bot Responses",
            "",
            "Run /analyze first. The bot reads the latest saved CSV outputs; /signals and /strongbuy do not refresh prices by themselves.",
            "",
            "Row format:",
            "Company (TICKER) | Strategy | Score N | Trigger: date | Data: date",
            "",
            "Company/Ticker: the stock being evaluated.",
            "Strategy: the rule that produced the signal, such as MACD, VWAP, ATR_Breakout, Donchian_Channel, EMA_Crossover, or Supertrend.",
            "Score: 0 to 100 style ranking. Higher is better, but it is not a price target and not a guarantee.",
            "Trigger: when the latest BUY or SELL signal appeared.",
            "Data: the newest market data date used in that run.",
            "",
            "Decision labels:",
            "Strong Buy: strict filter passed. It needs a recent BUY, score at least 70, positive return, positive Sharpe, acceptable drawdown, enough trades, and no major warning.",
            "Watch: interesting candidate, but it missed at least one Strong Buy filter. Review manually before acting.",
            "No Strong Buy. Top Watch Candidates: there are no strict Strong Buy rows, so the bot shows the best Watch candidates instead.",
            "Reason: explains why a Watch candidate did not become Strong Buy, for example underperformed buy-and-hold, max drawdown exceeds limit, score below 70, or BUY signal is not recent.",
            "Insufficient Evidence: signal is too old, history is too short, data is stale, trades are too few, or the result is too fragile.",
            "Avoid: weak, negative, or risky setup.",
            "Sell Alert: a saved holding has a recent SELL signal.",
            "Risk Alert: a saved holding has risk conditions such as severe drawdown, stale/bad data, or weak performance.",
            "Overbought/oversold: current conditions, not automatic SELL/BUY instructions. A reversal-confirmed label additionally needs independent evidence and an exit event.",
            "",
            "Useful commands:",
            "/signals shows both markets. /signalsmy and /signalsus filter by market.",
            "/strongbuy shows both markets. /strongbuymy and /strongbuyus filter by market.",
            "/sellalerts checks your saved holdings. Add holdings with /addholding TICKER MARKET QTY AVG_PRICE.",
            "/status shows the latest run counts and timestamp.",
            "",
            "Important: this is research and paper-trading support only. No automatic trades are placed. Always review manually with your broker before trading.",
        ]
    )


async def readguide_command(update, context) -> None:
    await _reply(update, readguide_text())


def analysismethod_text() -> str:
    return "\n".join(
        [
            "Analysis Method",
            "",
            "1. Build universe",
            "The bot reads Malaysia and US tickers from data/universe/*.csv. /updateuniverse refreshes those lists from online market-cap sources.",
            "",
            "2. Load price data",
            "For each ticker, it loads OHLCV price data from yfinance or the local cache. Dry-run mode uses synthetic test data.",
            "",
            "3. Validate data quality",
            "It checks for missing columns, bad prices, stale data, short history, and severe recent drops. Bad or weak data lowers confidence.",
            "",
            "4. Run strategies",
            "Each stock is tested across Supertrend, EMA_Crossover, Donchian_Channel, ATR_Breakout, VWAP, and MACD unless you choose a smaller set.",
            "",
            "Strategy idea:",
            "Supertrend: trend turns bullish when price breaks above an ATR-based band.",
            "EMA_Crossover: bullish when fast EMA is above slow EMA.",
            "Donchian_Channel: bullish breakout above recent highs, bearish break below recent lows.",
            "ATR_Breakout: bullish or bearish move larger than recent volatility.",
            "VWAP: bullish when price is above rolling VWAP.",
            "MACD: bullish when MACD is above its signal line.",
            "",
            "5. Backtest each strategy",
            "The bot simulates being in the stock while the strategy position is active. It calculates total return, buy-and-hold return, excess return, Sharpe ratio, max drawdown, win rate, profit factor, and completed trades.",
            "",
            "6. Score the setup",
            "The score combines latest signal, trade count, return, excess return, Sharpe, drawdown, win rate, profit factor, data quality, and holding risk. Higher is better, but it is not a prediction or price target.",
            "",
            "7. Create labels",
            "Strong Buy needs a recent BUY, enough completed trades, score at least 70, positive return, positive Sharpe, acceptable drawdown, and no major warning.",
            "Watch means the setup is interesting but missed at least one strict Strong Buy filter.",
            "Insufficient Evidence means the signal is old, history is short, data is stale, trades are too few, or the result is fragile.",
            "Avoid means the setup is weak, negative, or risky.",
            "Sell Alert and Risk Alert only apply to stocks you saved with /addholding.",
            "Separately, RSI, Stochastic, Williams %R, Bollinger %B, and MFI identify overbought/oversold conditions. Reversal confirmation and trend context are scored independently; an extreme oscillator alone is never converted into BUY or SELL.",
            "",
            "8. Save outputs",
            "Results are saved in outputs/latest_signals.csv, strong_signals.csv, holdings_alerts.csv, and run_summary.json. Telegram commands read these saved outputs.",
            "",
            "Important: this is rule-based research support only. It does not use AI prediction, does not read live news, and does not place trades.",
        ]
    )


async def analysismethod_command(update, context) -> None:
    await _reply(update, analysismethod_text())


async def update_universe_command(update, context) -> None:
    top_n = config.DEFAULT_WATCHLIST_TOP_N
    await _reply(update, f"Universe refresh started for top {top_n} Malaysia and US stocks.")
    try:
        from src.watchlist_fetcher import refresh_top_watchlists

        counts = await asyncio.to_thread(refresh_top_watchlists, top_n)
    except Exception as exc:
        logger.exception("Universe refresh failed.")
        await _reply(update, f"Universe refresh failed: {exc}")
        return
    await _reply(update, format_universe_refresh_message(counts, top_n))


async def analyze_command(update, context) -> None:
    await _reply(update, "Analysis started. I will send a summary when it finishes.")
    from src.signal_engine import run_daily_analysis

    summary = await asyncio.to_thread(run_daily_analysis, send_telegram=True)
    await _reply(
        update,
        f"Analysis finished. Stocks analyzed: {summary.get('stocks_analyzed', 0)}. Strong Buy: {summary.get('strong_buy_count', 0)}.",
    )


async def status_command(update, context) -> None:
    path = config.OUTPUTS_DIR / "run_summary.json"
    if not path.exists():
        await _reply(update, "No run summary found yet.")
        return
    summary = json.loads(path.read_text(encoding="utf-8"))
    await _reply(
        update,
        "\n".join(
            [
                "Latest run status:",
                f"Finished UTC: {summary.get('run_finished_utc')}",
                f"Markets: {', '.join(summary.get('markets_analyzed', []))}",
                f"Stocks analyzed: {summary.get('stocks_analyzed', 0)}",
                f"Strong Buy: {summary.get('strong_buy_count', 0)}",
                f"Holdings alerts: {summary.get('holdings_alert_count', 0)}",
                f"Oversold: {summary.get('market_conditions', {}).get('oversold_count', 0)}",
                f"Overbought: {summary.get('market_conditions', {}).get('overbought_count', 0)}",
                f"Reversal confirmed: {summary.get('market_conditions', {}).get('reversal_confirmed_count', 0)}",
            ]
        ),
    )


def help_text() -> str:
    lines = [
        "STOCK SIGNAL BOT",
        "",
        "Quick start:",
        "1. Run /analyze for fresh results",
        "2. Open /strongbuy to see the best candidates",
        "3. Use /readguide if a result is unclear",
    ]
    for heading, commands in HELP_SECTIONS:
        lines.extend(["", heading])
        lines.extend(f"{command} — {description}" for command, description in commands)
    lines.extend(
        [
            "",
            "Example: /addholding AAPL US 10 190.50",
            "",
            "Analysis: 1D (daily) candles | Malaysia + US",
            "Research only—this bot never places trades.",
        ]
    )
    return "\n".join(lines)


def run_bot() -> bool:
    if not config.TELEGRAM_BOT_TOKEN:
        print("TELEGRAM_BOT_TOKEN is not configured. Copy .env.example to .env and add your token.")
        return False
    try:
        from telegram.ext import Application, CallbackQueryHandler, CommandHandler, MessageHandler, filters
    except ImportError:
        print("python-telegram-bot is not installed. Run pip install -r requirements.txt.")
        return False

    with _bot_process_lock() as acquired:
        if not acquired:
            return False

        application = Application.builder().token(config.TELEGRAM_BOT_TOKEN).build()
        application.add_handler(CommandHandler("start", start_command))
        application.add_handler(CommandHandler("help", start_command))
        application.add_handler(CommandHandler("holdings", holdings_command))
        application.add_handler(CommandHandler(["addholding", "addholdings"], addholding_command))
        application.add_handler(CommandHandler("removeholding", removeholding_command))
        application.add_handler(CommandHandler("updateholding", updateholding_command))
        application.add_handler(CommandHandler("clearholdings", clearholdings_command))
        application.add_handler(MessageHandler(filters.Regex(r"^/signals-my(?:@\w+)?(?:\s|$)"), signals_my_command))
        application.add_handler(MessageHandler(filters.Regex(r"^/signals-us(?:@\w+)?(?:\s|$)"), signals_us_command))
        application.add_handler(MessageHandler(filters.Regex(r"^/oversold-my(?:@\w+)?(?:\s|$)"), oversold_my_command))
        application.add_handler(MessageHandler(filters.Regex(r"^/oversold-us(?:@\w+)?(?:\s|$)"), oversold_us_command))
        application.add_handler(MessageHandler(filters.Regex(r"^/overbought-my(?:@\w+)?(?:\s|$)"), overbought_my_command))
        application.add_handler(MessageHandler(filters.Regex(r"^/overbought-us(?:@\w+)?(?:\s|$)"), overbought_us_command))
        application.add_handler(MessageHandler(filters.Regex(r"^/strongbuy-my(?:@\w+)?(?:\s|$)"), strongbuy_my_command))
        application.add_handler(MessageHandler(filters.Regex(r"^/strongbuy-us(?:@\w+)?(?:\s|$)"), strongbuy_us_command))
        application.add_handler(MessageHandler(filters.Regex(r"^/update-universe(?:@\w+)?(?:\s|$)"), update_universe_command))
        application.add_handler(MessageHandler(filters.Regex(r"^/refresh-watchlists(?:@\w+)?(?:\s|$)"), update_universe_command))
        application.add_handler(MessageHandler(filters.Regex(r"^/read-guide(?:@\w+)?(?:\s|$)"), readguide_command))
        application.add_handler(MessageHandler(filters.Regex(r"^/analysis-method(?:@\w+)?(?:\s|$)"), analysismethod_command))
        application.add_handler(CommandHandler("signals", signals_command))
        application.add_handler(CommandHandler("signalsmy", signals_my_command))
        application.add_handler(CommandHandler("signalsus", signals_us_command))
        application.add_handler(CommandHandler("analysedstocks", analysedstocks_command))
        application.add_handler(CommandHandler("stockanalysis", stockanalysis_command))
        application.add_handler(CallbackQueryHandler(analysedstocks_callback, pattern=r"^(stockanalysis|stockpage):"))
        application.add_handler(CommandHandler("signals_my", signals_my_command))
        application.add_handler(CommandHandler("signals_us", signals_us_command))
        application.add_handler(CommandHandler("strongbuy", strongbuy_command))
        application.add_handler(CommandHandler(["strongbuymy", "strongbuy_my"], strongbuy_my_command))
        application.add_handler(CommandHandler(["strongbuyus", "strongbuy_us"], strongbuy_us_command))
        application.add_handler(CommandHandler("sellalerts", sellalerts_command))
        application.add_handler(CommandHandler("tradestatus", tradestatus_command))
        application.add_handler(CommandHandler("oversold", oversold_command))
        application.add_handler(CommandHandler(["oversold_my", "oversoldmy"], oversold_my_command))
        application.add_handler(CommandHandler(["oversold_us", "oversoldus"], oversold_us_command))
        application.add_handler(CommandHandler("overbought", overbought_command))
        application.add_handler(CommandHandler(["overbought_my", "overboughtmy"], overbought_my_command))
        application.add_handler(CommandHandler(["overbought_us", "overboughtus"], overbought_us_command))
        application.add_handler(CommandHandler(["readguide", "read_guide"], readguide_command))
        application.add_handler(CommandHandler(["analysismethod", "analysis_method"], analysismethod_command))
        application.add_handler(
            CommandHandler(
                ["updateuniverse", "update_universe", "refreshwatchlists", "refresh_watchlists"],
                update_universe_command,
            )
        )
        application.add_handler(CommandHandler("analyze", analyze_command))
        application.add_handler(CommandHandler("status", status_command))
        application.add_handler(MessageHandler(filters.COMMAND, unknown_command))
        application.add_error_handler(telegram_error_handler)
        print("Telegram bot is running. Press Ctrl+C to stop.")
        application.run_polling()
    return True
