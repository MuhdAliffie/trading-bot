import config
from src.signal_scoring import label_signal, score_signal


def test_strong_buy_requires_enough_evidence():
    row = {
        "latest_signal": "BUY",
        "signal_is_recent": True,
        "num_completed_trades": max(config.MIN_COMPLETED_TRADES - 1, 0),
        "total_return": 0.50,
        "excess_return": 0.20,
        "sharpe_ratio": 1.0,
        "max_drawdown": -0.10,
        "win_rate": 0.60,
        "profit_factor": 2.0,
        "serious_data_warning": False,
        "data_quality_warnings": "",
        "reliability_warning": "",
        "is_stale": False,
        "not_enough_history": False,
        "open_position_only": False,
        "severe_drop": False,
    }
    assert label_signal(row, score_signal(row)) == "Insufficient Evidence"


def test_sell_alert_triggers_for_held_stock():
    row = {
        "latest_signal": "SELL",
        "signal_is_recent": True,
        "num_completed_trades": 0,
        "total_return": -0.10,
        "excess_return": -0.20,
        "sharpe_ratio": -0.5,
        "max_drawdown": -0.20,
        "win_rate": 0.20,
        "profit_factor": 0.5,
        "serious_data_warning": False,
        "data_quality_warnings": "",
        "reliability_warning": "completed trades below minimum",
        "is_stale": False,
        "not_enough_history": False,
        "open_position_only": False,
        "severe_drop": False,
    }
    assert label_signal(row, score_signal(row), holding={"ticker": "AAPL"}) == "Sell Alert"


def test_default_markets_are_malaysia_and_us_only():
    assert config.REGIONS == ["Malaysia", "US"]

