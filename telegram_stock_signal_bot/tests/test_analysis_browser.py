import pandas as pd
import pytest

from src.analysis_browser import filter_analysed_stocks, format_stock_analysis, get_stock_analysis, list_analysed_stocks, normalize_requested_ticker


def saved_signals():
    return pd.DataFrame([
        {"ticker": "AAPL", "company_name": "Apple", "region": "US", "strategy": "MACD", "latest_signal": "BUY", "decision_label": "Watch", "score": 72, "current_price": 195, "latest_data_date": "2026-07-14", "latest_signal_date": "2026-07-13", "reliability_warning": ""},
        {"ticker": "aapl", "company_name": "Apple", "region": "US", "strategy": "VWAP", "latest_signal": "BUY", "decision_label": "Strong Buy", "score": 82, "current_price": 195, "latest_data_date": "2026-07-14", "latest_signal_date": "2026-07-14", "reliability_warning": ""},
        {"ticker": "1155.KL", "company_name": "Maybank", "region": "Malaysia", "strategy": "EMA_Crossover", "latest_signal": "HOLD", "decision_label": "Watch", "score": 65, "current_price": 10.2, "latest_data_date": "2026-07-14", "latest_signal_date": "2026-07-10", "reliability_warning": "old signal"},
    ])


def saved_conditions():
    return pd.DataFrame([{
        "ticker": "AAPL", "analysis_date": "2026-07-14", "condition_classification": "OVERSOLD_REVERSAL_CONFIRMED",
        "trend_context": "UPTREND_PULLBACK", "oversold_score": 70, "overbought_score": 0, "condition_confidence": 80,
        "rsi": 29, "stoch_k": 18, "stoch_d": 15, "williams_r": -85, "bollinger_percent_b": .1, "mfi": 19,
        "confirmation_events": "RSI crossed above 30", "rationale": "Three families confirmed.", "risk_warnings": "",
    }])


def test_list_analysed_stocks_deduplicates_case_and_uses_best_score():
    stocks = list_analysed_stocks(saved_signals())
    assert stocks["ticker"].tolist() == ["1155.KL", "AAPL"]
    apple = stocks[stocks["ticker"] == "AAPL"].iloc[0]
    assert apple["signal_score"] == 82
    assert "Strong Buy" in apple["main_signal"]


def test_analysed_stocks_can_be_filtered_by_market():
    stocks = list_analysed_stocks(saved_signals())
    assert filter_analysed_stocks(stocks, "my")["ticker"].tolist() == ["1155.KL"]
    assert filter_analysed_stocks(stocks, "us")["ticker"].tolist() == ["AAPL"]
    with pytest.raises(ValueError, match="Malaysia or US"):
        filter_analysed_stocks(stocks, "Europe")


def test_get_stock_analysis_is_case_insensitive_and_merges_condition_data():
    detail = get_stock_analysis(saved_signals(), saved_conditions(), "aApL")
    assert detail["ticker"] == "AAPL"
    assert len(detail["strategies"]) == 2
    assert detail["condition"]["condition_classification"] == "OVERSOLD_REVERSAL_CONFIRMED"
    text = format_stock_analysis(detail)
    assert "Strategy results" in text
    assert "RSI 29.00" in text
    assert "UPTREND_PULLBACK" in text


def test_stock_analysis_handles_missing_condition_and_unknown_ticker():
    detail = get_stock_analysis(saved_signals(), pd.DataFrame(), "1155.kl")
    assert "unavailable" in format_stock_analysis(detail).lower()
    assert get_stock_analysis(saved_signals(), saved_conditions(), "MSFT") is None


@pytest.mark.parametrize("ticker", ["", "AAPL!", "../../secret", "AAPL MSFT"])
def test_invalid_ticker_is_rejected(ticker):
    with pytest.raises(ValueError, match="Invalid ticker"):
        normalize_requested_ticker(ticker)


def test_empty_saved_output_returns_empty_stock_list():
    assert list_analysed_stocks(pd.DataFrame()).empty
