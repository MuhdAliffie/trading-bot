from __future__ import annotations

import math

import numpy as np
import pandas as pd


def _completed_trade_returns(frame: pd.DataFrame) -> tuple[list[float], bool]:
    in_position = False
    entry_price = 0.0
    returns: list[float] = []
    for _, row in frame.iterrows():
        signal = row.get("strategy_signal", "HOLD")
        close = float(row["Close"])
        if signal == "BUY" and not in_position:
            in_position = True
            entry_price = close
        elif signal == "SELL" and in_position:
            if entry_price > 0:
                returns.append(close / entry_price - 1)
            in_position = False
            entry_price = 0.0
    return returns, in_position


def run_backtest(strategy_frame: pd.DataFrame) -> dict:
    frame = strategy_frame.dropna(subset=["Close"]).copy()
    if frame.empty:
        return {
            "num_completed_trades": 0,
            "total_return": 0.0,
            "buy_hold_return": 0.0,
            "excess_return": 0.0,
            "sharpe_ratio": 0.0,
            "max_drawdown": 0.0,
            "win_rate": 0.0,
            "profit_factor": 0.0,
            "open_position_only": False,
            "latest_signal": "HOLD",
            "latest_signal_date": None,
            "current_position": False,
            "current_price": None,
        }

    position = frame["position"].fillna(0).astype(int)
    daily_returns = frame["Close"].pct_change().fillna(0)
    strategy_returns = daily_returns * position.shift(1).fillna(0)
    equity = (1 + strategy_returns).cumprod()
    total_return = float(equity.iloc[-1] - 1)
    buy_hold_return = float(frame["Close"].iloc[-1] / frame["Close"].iloc[0] - 1)
    excess_return = total_return - buy_hold_return
    return_std = float(strategy_returns.std())
    sharpe = 0.0 if return_std == 0 or math.isnan(return_std) else float(strategy_returns.mean() / return_std * np.sqrt(252))
    drawdown = equity / equity.cummax() - 1
    max_drawdown = float(drawdown.min())

    trades, in_position = _completed_trade_returns(frame)
    wins = [value for value in trades if value > 0]
    losses = [value for value in trades if value <= 0]
    win_rate = float(len(wins) / len(trades)) if trades else 0.0
    if losses:
        profit_factor = float(sum(wins) / abs(sum(losses))) if wins else 0.0
    elif wins:
        profit_factor = float("inf")
    else:
        profit_factor = 0.0

    signal_rows = frame[frame["strategy_signal"].isin(["BUY", "SELL"])]
    if signal_rows.empty:
        latest_signal = "HOLD"
        latest_signal_date = None
    else:
        latest_signal = str(signal_rows["strategy_signal"].iloc[-1])
        latest_signal_date = signal_rows.index[-1].date().isoformat()

    return {
        "num_completed_trades": int(len(trades)),
        "total_return": total_return,
        "buy_hold_return": buy_hold_return,
        "excess_return": excess_return,
        "sharpe_ratio": sharpe,
        "max_drawdown": max_drawdown,
        "win_rate": win_rate,
        "profit_factor": profit_factor,
        "open_position_only": bool(len(trades) == 0 and in_position),
        "latest_signal": latest_signal,
        "latest_signal_date": latest_signal_date,
        "current_position": bool(position.iloc[-1] == 1),
        "current_price": float(frame["Close"].iloc[-1]),
    }

