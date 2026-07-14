import numpy as np
import pandas as pd
import pytest

from src.market_conditions import _score_row, analyze_market_condition, calculate_condition_indicators


def ohlcv(close, volume=1_000_000):
    close = np.asarray(close, dtype=float)
    index = pd.bdate_range("2025-01-01", periods=len(close))
    return pd.DataFrame({"Open": close, "High": close * 1.01, "Low": close * .99, "Close": close, "Volume": volume}, index=index)


def scored_row(**changes):
    values = dict(Close=100, rsi=50, stoch_k=50, stoch_d=50, williams_r=-50,
                  bollinger_percent_b=.5, mfi=50, ema50=100, ema200=100,
                  macd_histogram=0, vwap=100)
    values.update(changes)
    return pd.Series(values, name=pd.Timestamp("2026-01-02"))


def test_rsi_boundary_values_contribute_to_both_condition_scores():
    previous = scored_row(); previous.name = pd.Timestamp("2026-01-01")
    low = _score_row(scored_row(rsi=30), previous, {"ticker": "AAPL", "company_name": "Apple", "region": "US"})
    high = _score_row(scored_row(rsi=70), previous, {"ticker": "1155.KL", "company_name": "Maybank", "region": "Malaysia"})
    assert low["oversold_score"] == 20
    assert high["overbought_score"] == 20


def test_stochastic_bullish_crossover_is_reversal_confirmation():
    previous = scored_row(stoch_k=10, stoch_d=15); previous.name = pd.Timestamp("2026-01-01")
    result = _score_row(scored_row(stoch_k=18, stoch_d=16, williams_r=-90, mfi=15), previous, {"ticker": "AAPL", "company_name": "", "region": "US"})
    assert "Stochastic bullish crossover" in result["confirmation_events"]
    assert result["condition_classification"] == "OVERSOLD_REVERSAL_CONFIRMED"


@pytest.mark.parametrize("williams,side", [(-80, "oversold_score"), (-20, "overbought_score")])
def test_williams_r_boundaries(williams, side):
    previous = scored_row(); previous.name = pd.Timestamp("2026-01-01")
    assert _score_row(scored_row(williams_r=williams), previous, {"ticker": "AAPL", "company_name": "", "region": "US"})[side] == 15


def test_bollinger_reentry_is_confirmation_not_automatic_trade():
    previous = scored_row(bollinger_percent_b=-.1); previous.name = pd.Timestamp("2026-01-01")
    result = _score_row(scored_row(bollinger_percent_b=.1), previous, {"ticker": "AAPL", "company_name": "", "region": "US"})
    assert "closed back inside lower" in result["confirmation_events"]
    assert result["actionable_candidate"] is False


def test_mfi_missing_or_zero_volume_is_safe():
    frame = calculate_condition_indicators(ohlcv(np.linspace(90, 110, 80), volume=0))
    assert frame["mfi"].isna().all()


def test_composite_strong_oversold_and_overbought():
    previous = scored_row(ema200=101); previous.name = pd.Timestamp("2026-01-01")
    uptrend_previous = scored_row(ema200=99); uptrend_previous.name = pd.Timestamp("2026-01-01")
    meta = {"ticker": "AAPL", "company_name": "Apple", "region": "US"}
    oversold = _score_row(scored_row(rsi=15, stoch_k=10, stoch_d=10, williams_r=-90, bollinger_percent_b=-.1, mfi=10, Close=80, ema50=90, ema200=100), previous, meta)
    overbought = _score_row(scored_row(rsi=85, stoch_k=90, stoch_d=90, williams_r=-10, bollinger_percent_b=1.1, mfi=90, Close=120, ema50=110, ema200=100), uptrend_previous, meta)
    assert oversold["condition_classification"] == "STRONGLY_OVERSOLD"
    assert overbought["condition_classification"] == "STRONGLY_OVERBOUGHT"
    assert "Falling-knife" in oversold["risk_warnings"]
    assert "overbought can persist" in overbought["risk_warnings"]


def test_neutral_and_conflicting_indicators_do_not_become_actionable():
    previous = scored_row(); previous.name = pd.Timestamp("2026-01-01")
    meta = {"ticker": "AAPL", "company_name": "", "region": "US"}
    neutral = _score_row(scored_row(), previous, meta)
    conflict = _score_row(scored_row(rsi=25, williams_r=-10), previous, meta)
    assert neutral["condition_classification"] == "NEUTRAL"
    assert conflict["actionable_candidate"] is False


def test_empty_and_insufficient_history_raise_clear_error():
    with pytest.raises(ValueError, match="insufficient history"):
        analyze_market_condition(pd.DataFrame(), {"ticker": "AAPL", "company_name": "", "region": "US"})


def test_constant_prices_and_nan_values_do_not_crash():
    frame = ohlcv(np.full(250, 100.0))
    frame.loc[frame.index[10], "Volume"] = np.nan
    result = analyze_market_condition(frame, {"ticker": "1155.KL", "company_name": "Maybank", "region": "Malaysia"})
    assert result["ticker"].endswith(".KL")
    assert result["condition_classification"] == "NEUTRAL"
