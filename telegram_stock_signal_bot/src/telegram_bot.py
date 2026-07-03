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
from src.holdings import add_holding, clear_holdings, list_holdings, remove_holding, update_holding
from src.storage import load_output_csv

logger = logging.getLogger(__name__)

MAX_TELEGRAM_LENGTH = 3500
BOT_LOCK_PATH = config.STATE_DIR / "telegram_bot.lock"

HELP_COMMANDS = [
    ("/start", "Show the bot intro and command list."),
    ("/help", "Show all commands and what each one does."),
    ("/holdings", "List your saved holdings with quantity and average price."),
    ("/addholding TICKER MARKET QTY AVG_PRICE", "Add or replace a holding, for example /addholding AAPL US 10 190.50."),
    ("/removeholding TICKER", "Remove one holding from the local database."),
    ("/updateholding TICKER QTY AVG_PRICE", "Update quantity and average price for an existing holding."),
    ("/clearholdings", "Delete all saved holdings."),
    ("/signals", "Show the latest top signal rows from the most recent analysis."),
    ("/strongbuy", "Show the latest Strong Buy candidates."),
    ("/sellalerts", "Show Sell Alert and Risk Alert rows for your holdings."),
    ("/analyze", "Run the daily Malaysia and US analysis, then send the Telegram summary."),
    ("/status", "Show the latest run status, counts, and timestamp."),
]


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
        "No automatic trades were placed. Review manually in Moomoo before trading."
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
        lines.append(
            f"{row['ticker']} | {row['market']} | Qty {row['quantity']} | Avg {row['average_price']}"
        )
    return "\n".join(lines)


async def _reply(update, text: str) -> None:
    await update.message.reply_text(_trim_message(text))


async def start_command(update, context) -> None:
    await _reply(update, help_text())


async def holdings_command(update, context) -> None:
    await _reply(update, _holdings_text())


async def addholding_command(update, context) -> None:
    if len(context.args) < 4:
        await _reply(update, "Usage: /addholding TICKER MARKET QTY AVG_PRICE")
        return
    ticker, market, qty, avg = context.args[:4]
    add_holding(ticker, market, float(qty), float(avg))
    await _reply(update, f"Added holding: {ticker.upper()}")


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
    if frame.empty:
        await _reply(update, "No latest signal file found. Run /analyze first.")
        return
    actionable_labels = ["Strong Buy", "Watch", "Sell Alert", "Risk Alert"]
    actionable = frame[frame["decision_label"].isin(actionable_labels)].copy()
    if actionable.empty:
        await _reply(update, "No recent actionable signals found. Run /strongbuy or check outputs/latest_signals.csv for all rows.")
        return
    actionable = actionable.sort_values("score", ascending=False).head(10)
    await _reply(update, _format_signal_rows(actionable, "Latest Actionable Signals", 10))


async def strongbuy_command(update, context) -> None:
    frame = load_output_csv("strong_signals.csv")
    await _reply(update, _format_signal_rows(frame, "Strong Buy Candidates", 10))


async def sellalerts_command(update, context) -> None:
    frame = load_output_csv("holdings_alerts.csv")
    await _reply(update, _format_holdings_alerts(frame, 10))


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
            ]
        ),
    )


def help_text() -> str:
    lines = [
        "Telegram Stock Signal Bot",
        "",
        "Commands:",
    ]
    lines.extend(f"{command} - {description}" for command, description in HELP_COMMANDS)
    lines.extend(
        [
            "",
            "Markets: Malaysia and US only.",
            "Research and paper-trading support only. No automatic trades are placed.",
        ]
    )
    return "\n".join(lines)


def run_bot() -> bool:
    if not config.TELEGRAM_BOT_TOKEN:
        print("TELEGRAM_BOT_TOKEN is not configured. Copy .env.example to .env and add your token.")
        return False
    try:
        from telegram.ext import Application, CommandHandler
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
        application.add_handler(CommandHandler("addholding", addholding_command))
        application.add_handler(CommandHandler("removeholding", removeholding_command))
        application.add_handler(CommandHandler("updateholding", updateholding_command))
        application.add_handler(CommandHandler("clearholdings", clearholdings_command))
        application.add_handler(CommandHandler("signals", signals_command))
        application.add_handler(CommandHandler("strongbuy", strongbuy_command))
        application.add_handler(CommandHandler("sellalerts", sellalerts_command))
        application.add_handler(CommandHandler("analyze", analyze_command))
        application.add_handler(CommandHandler("status", status_command))
        print("Telegram bot is running. Press Ctrl+C to stop.")
        application.run_polling()
    return True
