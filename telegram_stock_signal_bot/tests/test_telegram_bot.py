import pandas as pd

from src.telegram_bot import HELP_COMMANDS, MAX_TELEGRAM_LENGTH, format_analysis_messages, help_text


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
