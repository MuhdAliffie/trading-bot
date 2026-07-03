from __future__ import annotations

import numpy as np
import pandas as pd

import config


def _atr(df: pd.DataFrame, period: int) -> pd.Series:
    high_low = df["High"] - df["Low"]
    high_close = (df["High"] - df["Close"].shift()).abs()
    low_close = (df["Low"] - df["Close"].shift()).abs()
    true_range = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
    return true_range.rolling(period).mean()


def _signals_from_position(frame: pd.DataFrame, position: pd.Series) -> pd.DataFrame:
    output = frame.copy()
    clean_position = position.fillna(0).astype(int).clip(0, 1)
    previous = clean_position.shift(1).fillna(0).astype(int)
    output["position"] = clean_position
    output["strategy_signal"] = np.where(
        (clean_position == 1) & (previous == 0),
        "BUY",
        np.where((clean_position == 0) & (previous == 1), "SELL", "HOLD"),
    )
    return output


def _state_from_buy_sell(buy_condition: pd.Series, sell_condition: pd.Series) -> pd.Series:
    state: list[int] = []
    current = 0
    for buy, sell in zip(buy_condition.fillna(False), sell_condition.fillna(False)):
        if buy:
            current = 1
        elif sell:
            current = 0
        state.append(current)
    return pd.Series(state, index=buy_condition.index)


def _ema_crossover(df: pd.DataFrame, params: dict) -> pd.DataFrame:
    fast = int(params.get("fast", 20))
    slow = int(params.get("slow", 50))
    frame = df.copy()
    frame["ema_fast"] = frame["Close"].ewm(span=fast, adjust=False).mean()
    frame["ema_slow"] = frame["Close"].ewm(span=slow, adjust=False).mean()
    return _signals_from_position(frame, frame["ema_fast"] > frame["ema_slow"])


def _macd(df: pd.DataFrame, params: dict) -> pd.DataFrame:
    fast = int(params.get("fast", 12))
    slow = int(params.get("slow", 26))
    signal_period = int(params.get("signal", 9))
    frame = df.copy()
    ema_fast = frame["Close"].ewm(span=fast, adjust=False).mean()
    ema_slow = frame["Close"].ewm(span=slow, adjust=False).mean()
    frame["macd"] = ema_fast - ema_slow
    frame["macd_signal"] = frame["macd"].ewm(span=signal_period, adjust=False).mean()
    frame["macd_histogram"] = frame["macd"] - frame["macd_signal"]
    return _signals_from_position(frame, frame["macd"] > frame["macd_signal"])


def _donchian(df: pd.DataFrame, params: dict) -> pd.DataFrame:
    period = int(params.get("period", 20))
    frame = df.copy()
    frame["donchian_high"] = frame["High"].rolling(period).max().shift(1)
    frame["donchian_low"] = frame["Low"].rolling(period).min().shift(1)
    buy = frame["Close"] > frame["donchian_high"]
    sell = frame["Close"] < frame["donchian_low"]
    return _signals_from_position(frame, _state_from_buy_sell(buy, sell))


def _atr_breakout(df: pd.DataFrame, params: dict) -> pd.DataFrame:
    period = int(params.get("atr_period", 14))
    multiplier = float(params.get("multiplier", 1.5))
    frame = df.copy()
    frame["atr"] = _atr(frame, period)
    previous_close = frame["Close"].shift(1)
    buy = frame["Close"] > previous_close + frame["atr"] * multiplier
    sell = frame["Close"] < previous_close - frame["atr"] * multiplier
    return _signals_from_position(frame, _state_from_buy_sell(buy, sell))


def _vwap(df: pd.DataFrame, params: dict) -> pd.DataFrame:
    period = int(params.get("period", 20))
    frame = df.copy()
    typical_price = (frame["High"] + frame["Low"] + frame["Close"]) / 3
    volume = frame["Volume"].replace(0, np.nan)
    frame["vwap"] = (typical_price * volume).rolling(period).sum() / volume.rolling(period).sum()
    return _signals_from_position(frame, frame["Close"] > frame["vwap"])


def _supertrend(df: pd.DataFrame, params: dict) -> pd.DataFrame:
    period = int(params.get("atr_period", 10))
    multiplier = float(params.get("multiplier", 3.0))
    frame = df.copy()
    frame["atr"] = _atr(frame, period)
    hl2 = (frame["High"] + frame["Low"]) / 2
    frame["supertrend_upper"] = hl2 + multiplier * frame["atr"]
    frame["supertrend_lower"] = hl2 - multiplier * frame["atr"]

    state: list[int] = []
    current = 0
    for _, row in frame.iterrows():
        upper = row["supertrend_upper"]
        lower = row["supertrend_lower"]
        close = row["Close"]
        if pd.isna(upper) or pd.isna(lower):
            state.append(current)
            continue
        if close > upper:
            current = 1
        elif close < lower:
            current = 0
        state.append(current)
    return _signals_from_position(frame, pd.Series(state, index=frame.index))


STRATEGY_BUILDERS = {
    "Supertrend": _supertrend,
    "EMA_Crossover": _ema_crossover,
    "Donchian_Channel": _donchian,
    "ATR_Breakout": _atr_breakout,
    "VWAP": _vwap,
    "MACD": _macd,
}


def calculate_selected_strategies(
    df: pd.DataFrame,
    selected_strategies: list[str],
    strategy_params: dict | None = None,
) -> dict[str, pd.DataFrame]:
    params = strategy_params or config.STRATEGY_PARAMS
    results: dict[str, pd.DataFrame] = {}
    for strategy in selected_strategies:
        if strategy not in STRATEGY_BUILDERS:
            raise ValueError(f"Unknown strategy: {strategy}")
        strategy_config = params.get(strategy, {})
        results[strategy] = STRATEGY_BUILDERS[strategy](df, strategy_config)
    return results

