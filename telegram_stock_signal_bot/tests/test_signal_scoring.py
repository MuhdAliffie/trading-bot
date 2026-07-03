import config
from src.signal_scoring import label_signal, score_signal


def strong_buy_row():
    return {
        "latest_signal": "BUY",
        "signal_is_recent": True,
        "num_completed_trades": config.MIN_COMPLETED_TRADES,
        "total_return": 0.45,
        "excess_return": 0.12,
        "sharpe_ratio": 1.4,
        "max_drawdown": -0.12,
        "win_rate": 0.65,
        "profit_factor": 2.2,
        "serious_data_warning": False,
        "data_quality_warnings": "",
        "reliability_warning": "",
        "is_stale": False,
        "not_enough_history": False,
        "open_position_only": False,
        "severe_drop": False,
    }


def test_score_signal_is_transparent():
    score = score_signal(strong_buy_row())
    assert 0 <= score["score"] <= 100
    assert "latest_signal_score" in score
    assert "drawdown_score" in score


def test_strong_buy_label_for_good_evidence():
    row = strong_buy_row()
    score = score_signal(row)
    assert label_signal(row, score) == "Strong Buy"

