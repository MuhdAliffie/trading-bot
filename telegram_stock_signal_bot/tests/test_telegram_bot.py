import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pandas as pd
from telegram.error import NetworkError

from src.telegram_bot import (
    HELP_COMMANDS,
    MAX_TELEGRAM_LENGTH,
    addholding_command,
    analysismethod_text,
    build_signals_message,
    build_strongbuy_message,
    build_market_conditions_message,
    format_universe_refresh_message,
    format_analysis_messages,
    help_text,
    readguide_text,
    telegram_error_handler,
    unknown_command,
)


def test_market_condition_telegram_format_is_compact_and_not_trade_instruction():
    frame = pd.DataFrame([{
        "ticker": "AAPL", "company_name": "Apple", "region": "US",
        "condition_classification": "OVERSOLD_REVERSAL_CONFIRMED", "oversold_score": 75,
        "condition_confidence": 82, "rsi": 28, "stoch_k": 18, "stoch_d": 15,
        "bollinger_percent_b": .08, "trend_context": "UPTREND_PULLBACK",
        "rationale": "Three independent families with bullish confirmation.", "risk_warnings": "",
    }])
    text = build_market_conditions_message(frame, "oversold", "US")
    assert len(text) <= MAX_TELEGRAM_LENGTH
    assert "not a BUY or SELL signal" in text
    assert "Reversal confirmed: Yes" in text


def test_telegram_network_errors_are_logged_as_recoverable(caplog):
    error = NetworkError("temporary read failure")
    context = SimpleNamespace(error=error)

    asyncio.run(telegram_error_handler(None, context))

    assert "polling will retry" in caplog.text


def test_unexpected_telegram_errors_keep_traceback_details(monkeypatch):
    log_error = Mock()
    monkeypatch.setattr("src.telegram_bot.logger.error", log_error)
    error = RuntimeError("handler failed")

    asyncio.run(telegram_error_handler(None, SimpleNamespace(error=error)))

    log_error.assert_called_once()
    assert log_error.call_args.kwargs["exc_info"][1] is error


def test_unknown_command_replies_with_help_direction():
    message = SimpleNamespace(text="/notacommand something", reply_text=AsyncMock())

    asyncio.run(unknown_command(SimpleNamespace(message=message), SimpleNamespace()))

    message.reply_text.assert_awaited_once_with(
        "Unknown command: /notacommand\nUse /help to see the available commands."
    )


def test_addholding_saves_then_immediately_analyzes(monkeypatch):
    save_holding = Mock()
    analyze_holding = Mock(return_value={"success": True, "strategy_count": 6, "warnings": []})
    monkeypatch.setattr("src.telegram_bot.add_holding", save_holding)
    monkeypatch.setattr("src.signal_engine.analyze_new_holding", analyze_holding)
    monkeypatch.setattr("src.telegram_bot.load_output_csv", lambda filename: pd.DataFrame())
    monkeypatch.setattr("src.telegram_bot.get_stock_analysis", lambda *args: None)
    message = SimpleNamespace(text="/addholding 2429.KL Malaysia 32 0.355", reply_text=AsyncMock())

    asyncio.run(
        addholding_command(
            SimpleNamespace(message=message),
            SimpleNamespace(args=["2429.KL", "Malaysia", "32", "0.355"]),
        )
    )

    save_holding.assert_called_once_with("2429.KL", "Malaysia", 32.0, 0.355)
    analyze_holding.assert_called_once_with("2429.KL", "Malaysia")
    replies = [call.args[0] for call in message.reply_text.await_args_list]
    assert "Fetching market data and analyzing it now" in replies[0]
    assert "Analysis finished for 2429.KL across 6 strategies" in replies[1]


def test_telegram_message_formatting_is_reasonable_length():
    summary = {
        "markets_analyzed": ["Malaysia", "US"],
        "stocks_analyzed": 2,
        "stocks_requested": 2,
        "strategies_used": ["MACD"],
        "elapsed_seconds": 12,
        "dry_run": True,
    }
    strong = pd.DataFrame(
        [
            {
                "ticker": "AAPL",
                "company_name": "Apple",
                "strategy": "MACD",
                "score": 82,
                "latest_signal_date": "2026-07-03",
                "latest_data_date": "2026-07-03",
            }
        ]
    )
    alerts = pd.DataFrame(
        [
            {
                "ticker": "AAPL",
                "company_name": "Apple",
                "strongest_label": "Sell Alert",
                "alert_reason": "1 strategies triggered SELL recently.",
                "unrealized_return": 0.05,
            }
        ]
    )
    messages = format_analysis_messages(summary, strong, alerts, ["AAPL: dry-run synthetic data"])
    assert messages
    assert all(len(message) <= MAX_TELEGRAM_LENGTH for message in messages)
    assert "Apple (AAPL)" in "\n".join(messages)
    assert "Trigger: 2026-07-03 | Data: 2026-07-03" in "\n".join(messages)
    assert "No automatic trades were placed" in messages[-1]


def test_help_text_lists_all_commands_with_descriptions():
    text = help_text()
    assert len(text) <= MAX_TELEGRAM_LENGTH
    for command, description in HELP_COMMANDS:
        assert command in text
        assert description in text


def test_signal_messages_can_be_filtered_by_market():
    frame = pd.DataFrame(
        [
            {
                "ticker": "AAPL",
                "company_name": "Apple",
                "region": "US",
                "strategy": "MACD",
                "decision_label": "Strong Buy",
                "score": 91,
                "latest_signal_date": "2026-07-03",
                "latest_data_date": "2026-07-03",
            },
            {
                "ticker": "1155.KL",
                "company_name": "Malayan Banking",
                "region": "Malaysia",
                "strategy": "VWAP",
                "decision_label": "Watch",
                "score": 78,
                "latest_signal_date": "2026-07-03",
                "latest_data_date": "2026-07-03",
            },
        ]
    )

    combined = build_signals_message(frame)
    malaysia = build_signals_message(frame, "Malaysia")
    us = build_signals_message(frame, "US")

    assert "Apple (AAPL)" in combined
    assert "Malayan Banking (1155.KL)" in combined
    assert "Malayan Banking (1155.KL)" in malaysia
    assert "Apple (AAPL)" not in malaysia
    assert "Apple (AAPL)" in us
    assert "Malayan Banking (1155.KL)" not in us


def test_strongbuy_messages_can_be_filtered_by_market():
    frame = pd.DataFrame(
        [
            {
                "ticker": "AAPL",
                "company_name": "Apple",
                "region": "US",
                "strategy": "MACD",
                "score": 91,
                "latest_signal_date": "2026-07-03",
                "latest_data_date": "2026-07-03",
            },
            {
                "ticker": "1155.KL",
                "company_name": "Malayan Banking",
                "region": "Malaysia",
                "strategy": "VWAP",
                "score": 88,
                "latest_signal_date": "2026-07-03",
                "latest_data_date": "2026-07-03",
            },
        ]
    )

    malaysia = build_strongbuy_message(frame, "Malaysia")
    us = build_strongbuy_message(frame, "US")

    assert "Malaysia Strong Buy Candidates" in malaysia
    assert "Malayan Banking (1155.KL)" in malaysia
    assert "Apple (AAPL)" not in malaysia
    assert "US Strong Buy Candidates" in us
    assert "Apple (AAPL)" in us
    assert "Malayan Banking (1155.KL)" not in us


def test_strongbuy_message_falls_back_to_watch_candidates_when_empty():
    strong = pd.DataFrame()
    latest = pd.DataFrame(
        [
            {
                "ticker": "AAPL",
                "company_name": "Apple",
                "region": "US",
                "strategy": "Donchian_Channel",
                "latest_signal": "BUY",
                "signal_is_recent": True,
                "decision_label": "Watch",
                "score": 74.41,
                "latest_signal_date": "2026-07-09",
                "num_completed_trades": 16,
                "total_return": 0.485931,
                "sharpe_ratio": 0.498043,
                "max_drawdown": -0.221597,
                "reliability_warning": "underperformed buy-and-hold",
            },
            {
                "ticker": "1155.KL",
                "company_name": "Malayan Banking",
                "region": "Malaysia",
                "strategy": "MACD",
                "latest_signal": "BUY",
                "signal_is_recent": True,
                "decision_label": "Watch",
                "score": 70.21,
                "latest_signal_date": "2026-07-06",
                "num_completed_trades": 46,
                "total_return": 0.247201,
                "sharpe_ratio": 0.524746,
                "max_drawdown": -0.111369,
                "reliability_warning": "underperformed buy-and-hold",
            },
        ]
    )

    text = build_strongbuy_message(strong, "US", latest_frame=latest)

    assert "US No Strong Buy. Top Watch Candidates" in text
    assert "Apple (AAPL)" in text
    assert "Malayan Banking (1155.KL)" not in text
    assert "Reason: underperformed buy-and-hold" in text


def test_universe_refresh_message_shows_requested_and_saved_counts():
    text = format_universe_refresh_message(
        {
            "Malaysia": 97,
            "US": 100,
            "sources": {
                "Malaysia": "https://scanner.tradingview.com/malaysia/scan",
                "US": "https://companiesmarketcap.com/usa/largest-companies-in-the-usa-by-market-cap/",
            },
        },
        requested_count=100,
    )

    assert "Requested: top 100 stocks per market." in text
    assert "Malaysia saved: 97" in text
    assert "US saved: 100" in text
    assert "Run /analyze" in text


def test_readguide_text_explains_bot_response_fields():
    text = readguide_text()

    assert len(text) <= MAX_TELEGRAM_LENGTH
    assert "Score" in text
    assert "Trigger" in text
    assert "Strong Buy" in text
    assert "No Strong Buy. Top Watch Candidates" in text
    assert "Sell Alert" in text
    assert "/signalsmy" in text


def test_analysismethod_text_explains_analysis_pipeline():
    text = analysismethod_text()

    assert len(text) <= MAX_TELEGRAM_LENGTH
    assert "Build universe" in text
    assert "Load price data" in text
    assert "Run strategies" in text
    assert "Backtest each strategy" in text
    assert "Strong Buy needs" in text
    assert "rule-based research support" in text
