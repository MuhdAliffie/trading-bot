import pandas as pd

from src.trade_status import analyze_trade_statuses, format_trade_status


def holding(entry=100, market="US"):
    return {"ticker": "AAPL", "market": market, "quantity": 10, "average_price": entry}


def signals(price=105, positions=None, recent=None, score=80, stale=False):
    positions = positions or {"Supertrend": True, "EMA_Crossover": True, "MACD": True, "VWAP": True, "Donchian_Channel": True, "ATR_Breakout": True}
    recent = recent or {}
    rows = []
    for name, position in positions.items():
        latest = recent.get(name, "HOLD")
        rows.append({
            "ticker": "AAPL", "company_name": "Apple", "region": "US", "strategy": name,
            "latest_signal": latest, "signal_is_recent": latest != "HOLD", "current_position": position,
            "decision_label": "Watch", "score": score, "current_price": price,
            "latest_data_date": "2026-07-14", "is_stale": stale, "not_enough_history": False,
            "serious_data_warning": False, "data_quality_warnings": "", "reliability_warning": "",
        })
    return pd.DataFrame(rows)


def condition(name="NEUTRAL", actionable=False, risk=""):
    return pd.DataFrame([{
        "ticker": "AAPL", "analysis_date": "2026-07-14", "condition_classification": name,
        "actionable_candidate": actionable, "risk_warnings": risk,
    }])


def status(signal_frame, condition_frame=None, entry=100):
    return analyze_trade_statuses([holding(entry)], signal_frame, condition_frame if condition_frame is not None else pd.DataFrame())[0]


def test_buy_more_requires_confirmed_reversal_trend_score_and_buy_agreement():
    report = status(signals(recent={"MACD": "BUY", "VWAP": "BUY"}), condition("OVERSOLD_REVERSAL_CONFIRMED", True))
    assert report["suggested_status"] == "BUY_MORE_CANDIDATE"
    assert "recent buy signals" in report["reason"]


def test_oversold_alone_does_not_recommend_buying_more():
    report = status(signals(), condition("STRONGLY_OVERSOLD", False))
    assert report["suggested_status"] == "HOLD"


def test_stop_loss_warning_requires_loss_and_independent_bearish_evidence():
    bearish = {name: False for name in ["Supertrend", "EMA_Crossover", "MACD", "VWAP", "Donchian_Channel", "ATR_Breakout"]}
    report = status(signals(price=80, positions=bearish, recent={"MACD": "SELL"}))
    assert report["suggested_status"] == "STOP_LOSS_WARNING"


def test_sell_review_requires_multiple_recent_sells_and_bearish_trend():
    bearish = {name: False for name in ["Supertrend", "EMA_Crossover", "MACD", "VWAP", "Donchian_Channel", "ATR_Breakout"]}
    report = status(signals(price=98, positions=bearish, recent={"MACD": "SELL", "VWAP": "SELL"}))
    assert report["suggested_status"] == "SELL_REVIEW"


def test_partial_profit_needs_profit_weakening_and_bearish_reversal():
    mixed = {"Supertrend": True, "EMA_Crossover": True, "MACD": False, "VWAP": False, "Donchian_Channel": True, "ATR_Breakout": True}
    report = status(signals(price=120, positions=mixed), condition("OVERBOUGHT_REVERSAL_CONFIRMED"))
    assert report["suggested_status"] == "TAKE_PARTIAL_PROFIT"


def test_stale_missing_and_unanalysed_holdings_are_insufficient():
    assert status(signals(stale=True))["suggested_status"] == "INSUFFICIENT_DATA"
    missing = analyze_trade_statuses([holding(market="Malaysia")], pd.DataFrame(), pd.DataFrame())[0]
    assert missing["suggested_status"] == "INSUFFICIENT_DATA"
    assert missing["currency"] == "MYR"


def test_duplicate_holding_case_is_deduplicated_and_format_is_explainable():
    reports = analyze_trade_statuses([holding(), {**holding(), "ticker": "aapl", "quantity": 20}], signals(), condition())
    assert len(reports) == 1
    assert reports[0]["quantity"] == 20
    text = format_trade_status(reports[0])
    assert "Position value" in text
    assert "Unrealised P/L" in text
    assert "Reason:" in text
    assert "No trade was placed or closed" in text
