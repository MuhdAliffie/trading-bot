from __future__ import annotations

import numpy as np
import pandas as pd

import config


CONDITION_COLUMNS = [
    "ticker", "company_name", "region", "analysis_date", "last_price", "rsi",
    "stoch_k", "stoch_d", "williams_r", "bollinger_percent_b", "mfi",
    "oversold_score", "overbought_score", "reversal_confirmation_score",
    "trend_context_score", "condition_confidence", "condition_classification",
    "trend_context", "confirmation_events", "indicator_families", "actionable_candidate",
    "risk_warnings", "rationale",
]


def _safe_div(numerator: pd.Series, denominator: pd.Series) -> pd.Series:
    return numerator / denominator.replace(0, np.nan)


def calculate_condition_indicators(df: pd.DataFrame) -> pd.DataFrame:
    """Calculate condition indicators using current/past bars only."""
    frame = df.copy()
    close, high, low = frame["Close"], frame["High"], frame["Low"]
    delta = close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / config.RSI_PERIOD, adjust=False, min_periods=config.RSI_PERIOD).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1 / config.RSI_PERIOD, adjust=False, min_periods=config.RSI_PERIOD).mean()
    rs = _safe_div(gain, loss)
    frame["rsi"] = 100 - 100 / (1 + rs)
    frame.loc[(loss == 0) & (gain > 0), "rsi"] = 100
    frame.loc[(loss == 0) & (gain == 0), "rsi"] = 50

    rolling_low = low.rolling(config.STOCH_K_PERIOD).min()
    rolling_high = high.rolling(config.STOCH_K_PERIOD).max()
    raw_k = 100 * _safe_div(close - rolling_low, rolling_high - rolling_low)
    frame["stoch_k"] = raw_k.rolling(config.STOCH_SMOOTHING).mean()
    frame["stoch_d"] = frame["stoch_k"].rolling(config.STOCH_D_PERIOD).mean()
    frame["williams_r"] = -100 * _safe_div(rolling_high - close, rolling_high - rolling_low)

    middle = close.rolling(config.BOLLINGER_PERIOD).mean()
    std = close.rolling(config.BOLLINGER_PERIOD).std(ddof=0)
    frame["bb_middle"] = middle
    frame["bb_upper"] = middle + config.BOLLINGER_STD_DEV * std
    frame["bb_lower"] = middle - config.BOLLINGER_STD_DEV * std
    frame["bb_width"] = _safe_div(frame["bb_upper"] - frame["bb_lower"], middle)
    frame["bollinger_percent_b"] = _safe_div(close - frame["bb_lower"], frame["bb_upper"] - frame["bb_lower"])

    volume = pd.to_numeric(frame.get("Volume"), errors="coerce")
    typical = (high + low + close) / 3
    flow = typical * volume
    positive = flow.where(typical.diff() > 0, 0.0).rolling(config.MFI_PERIOD).sum()
    negative = flow.where(typical.diff() < 0, 0.0).rolling(config.MFI_PERIOD).sum()
    ratio = _safe_div(positive, negative)
    frame["mfi"] = 100 - 100 / (1 + ratio)
    frame.loc[(negative == 0) & (positive > 0), "mfi"] = 100
    frame.loc[volume.isna() | (volume <= 0) | (volume.rolling(config.MFI_PERIOD).sum() <= 0), "mfi"] = np.nan

    frame["ema50"] = close.ewm(span=50, adjust=False).mean()
    frame["ema200"] = close.ewm(span=200, adjust=False).mean()
    macd = close.ewm(span=12, adjust=False).mean() - close.ewm(span=26, adjust=False).mean()
    frame["macd_histogram"] = macd - macd.ewm(span=9, adjust=False).mean()
    volume_clean = volume.replace(0, np.nan)
    frame["vwap"] = (typical * volume_clean).rolling(20).sum() / volume_clean.rolling(20).sum()
    return frame


def _finite(value) -> bool:
    return value is not None and pd.notna(value) and np.isfinite(float(value))


def _score_row(current: pd.Series, previous: pd.Series, ticker_meta: dict, critical_warning: str = "") -> dict:
    oversold = overbought = 0.0
    os_families: list[str] = []
    ob_families: list[str] = []
    bullish_confirmations: list[str] = []
    bearish_confirmations: list[str] = []
    rsi = current.get("rsi")
    if _finite(rsi):
        if rsi <= config.RSI_OVERSOLD:
            oversold += 20 + (10 if rsi <= config.RSI_EXTREME_OVERSOLD else 0); os_families.append("RSI")
        if rsi >= config.RSI_OVERBOUGHT:
            overbought += 20 + (10 if rsi >= config.RSI_EXTREME_OVERBOUGHT else 0); ob_families.append("RSI")
        if _finite(previous.get("rsi")) and previous.rsi <= config.RSI_OVERSOLD < rsi:
            bullish_confirmations.append("RSI crossed above oversold level"); oversold += 15; os_families.append("RSI")
        if _finite(previous.get("rsi")) and previous.rsi >= config.RSI_OVERBOUGHT > rsi:
            bearish_confirmations.append("RSI crossed below overbought level"); overbought += 15; ob_families.append("RSI")
    k, d, pk, pd_ = current.get("stoch_k"), current.get("stoch_d"), previous.get("stoch_k"), previous.get("stoch_d")
    if _finite(k) and _finite(d):
        if k <= config.STOCH_OVERSOLD and d <= config.STOCH_OVERSOLD: oversold += 15; os_families.append("Stochastic")
        if k >= config.STOCH_OVERBOUGHT and d >= config.STOCH_OVERBOUGHT: overbought += 15; ob_families.append("Stochastic")
        if _finite(pk) and _finite(pd_) and pk <= pd_ and k > d and min(pk, pd_, k, d) <= config.STOCH_OVERSOLD + 10:
            bullish_confirmations.append("Stochastic bullish crossover"); oversold += 15; os_families.append("Stochastic")
        if _finite(pk) and _finite(pd_) and pk >= pd_ and k < d and max(pk, pd_, k, d) >= config.STOCH_OVERBOUGHT - 10:
            bearish_confirmations.append("Stochastic bearish crossover"); overbought += 15; ob_families.append("Stochastic")
    wr = current.get("williams_r")
    if _finite(wr) and wr <= config.WILLIAMS_R_OVERSOLD: oversold += 15; os_families.append("Williams %R")
    if _finite(wr) and wr >= config.WILLIAMS_R_OVERBOUGHT: overbought += 15; ob_families.append("Williams %R")
    percent_b = current.get("bollinger_percent_b")
    if _finite(percent_b) and percent_b <= 0: oversold += 25; os_families.append("Bollinger")
    if _finite(percent_b) and percent_b >= 1: overbought += 25; ob_families.append("Bollinger")
    previous_b = previous.get("bollinger_percent_b")
    if _finite(previous_b) and _finite(percent_b) and previous_b <= 0 < percent_b:
        bullish_confirmations.append("Price closed back inside lower Bollinger Band"); oversold += 20; os_families.append("Bollinger")
    if _finite(previous_b) and _finite(percent_b) and previous_b >= 1 > percent_b:
        bearish_confirmations.append("Price closed back inside upper Bollinger Band"); overbought += 20; ob_families.append("Bollinger")
    mfi = current.get("mfi")
    if _finite(mfi) and mfi <= config.MFI_OVERSOLD: oversold += 15; os_families.append("MFI")
    if _finite(mfi) and mfi >= config.MFI_OVERBOUGHT: overbought += 15; ob_families.append("MFI")

    close, ema50, ema200 = float(current.Close), float(current.ema50), float(current.ema200)
    ema200_rising = current.ema200 >= previous.ema200
    hist, previous_hist = current.macd_histogram, previous.macd_histogram
    if close > ema50 > ema200 and ema200_rising:
        context, trend_score = "UPTREND_CONTINUATION", 90
    elif close < ema50 < ema200 and not ema200_rising:
        context, trend_score = "DOWNTREND_CONTINUATION", 10
    elif oversold >= 25 and close > ema200:
        context, trend_score = "UPTREND_PULLBACK", 75
    elif oversold >= 50 and close < ema200 and _finite(hist) and _finite(previous_hist) and hist > previous_hist:
        context, trend_score = "DOWNTREND_EXHAUSTION", 45
    elif abs(close / ema50 - 1) < 0.03:
        context, trend_score = "RANGE_BOUND", 50
    else:
        context, trend_score = "UNCERTAIN", 50
    if _finite(hist) and _finite(previous_hist):
        if hist > previous_hist and oversold >= 25: bullish_confirmations.append("MACD histogram improving")
        if hist < previous_hist and overbought >= 25: bearish_confirmations.append("MACD histogram weakening")
    if _finite(current.get("vwap")) and _finite(previous.get("vwap")):
        if previous.Close <= previous.vwap and close > current.vwap: bullish_confirmations.append("Price reclaimed VWAP")
        if previous.Close >= previous.vwap and close < current.vwap: bearish_confirmations.append("Price lost VWAP")

    oversold, overbought = min(100.0, oversold), min(100.0, overbought)
    dominant = max(oversold, overbought)
    family_count = len(set(os_families if oversold >= overbought else ob_families))
    threshold = config.OVERSOLD_SCORE_THRESHOLD if oversold >= overbought else config.OVERBOUGHT_SCORE_THRESHOLD
    side = "OVERSOLD" if oversold >= overbought else "OVERBOUGHT"
    confirmations = bullish_confirmations if side == "OVERSOLD" else bearish_confirmations
    reversal_score = min(100, len(confirmations) * 25)
    if dominant < 25: classification = "NEUTRAL"
    elif dominant < threshold: classification = f"DEVELOPING_{side}"
    elif reversal_score >= 25 and family_count >= config.MIN_CONDITION_CONFIRMATIONS: classification = f"{side}_REVERSAL_CONFIRMED"
    elif dominant >= config.STRONG_CONDITION_SCORE_THRESHOLD: classification = f"STRONGLY_{side}"
    else: classification = side
    risks: list[str] = []
    if critical_warning: risks.append(critical_warning)
    if side == "OVERSOLD" and context == "DOWNTREND_CONTINUATION": risks.append("Falling-knife risk: strong downtrend")
    if side == "OVERBOUGHT" and context == "UPTREND_CONTINUATION": risks.append("Strong uptrend: overbought can persist")
    against_strong_trend = (side == "OVERSOLD" and context == "DOWNTREND_CONTINUATION") or (side == "OVERBOUGHT" and context == "UPTREND_CONTINUATION")
    actionable = bool(classification.endswith("REVERSAL_CONFIRMED") and family_count >= config.MIN_CONDITION_CONFIRMATIONS and len(confirmations) >= config.MIN_ACTIONABLE_CONFIRMATIONS and not critical_warning and not against_strong_trend)
    confidence = round(min(100, dominant * 0.7 + min(family_count, 4) * 5 + min(len(confirmations), 3) * 5), 1)
    rationale = f"{family_count} independent families support {side.lower()}; {len(confirmations)} confirmation event(s); context {context.replace('_', ' ').lower()}."
    return {
        **ticker_meta, "analysis_date": current.name.date().isoformat(), "last_price": round(close, 4),
        "rsi": round(float(rsi), 2) if _finite(rsi) else np.nan,
        "stoch_k": round(float(k), 2) if _finite(k) else np.nan, "stoch_d": round(float(d), 2) if _finite(d) else np.nan,
        "williams_r": round(float(wr), 2) if _finite(wr) else np.nan,
        "bollinger_percent_b": round(float(percent_b), 3) if _finite(percent_b) else np.nan,
        "mfi": round(float(mfi), 2) if _finite(mfi) else np.nan,
        "oversold_score": round(oversold, 1), "overbought_score": round(overbought, 1),
        "reversal_confirmation_score": reversal_score, "trend_context_score": trend_score,
        "condition_confidence": confidence, "condition_classification": classification,
        "trend_context": context, "confirmation_events": "; ".join(confirmations),
        "indicator_families": "; ".join(sorted(set(os_families if side == "OVERSOLD" else ob_families))),
        "actionable_candidate": actionable, "risk_warnings": "; ".join(risks), "rationale": rationale,
    }


def analyze_market_condition(df: pd.DataFrame, ticker_meta: dict, critical_warning: str = "") -> dict:
    if df is None or df.empty or len(df) < max(config.BOLLINGER_PERIOD, config.STOCH_K_PERIOD + 5):
        raise ValueError("insufficient history for market-condition analysis")
    enriched = calculate_condition_indicators(df)
    return _score_row(enriched.iloc[-1], enriched.iloc[-2], ticker_meta, critical_warning)


def evaluate_forward_returns(df: pd.DataFrame, ticker_meta: dict) -> list[dict]:
    """Evaluate historical conditions; forward prices never affect condition generation."""
    enriched = calculate_condition_indicators(df)
    rows: list[dict] = []
    start = max(200, config.BOLLINGER_PERIOD + 2)
    for position in range(start, len(enriched) - 1):
        scored = _score_row(enriched.iloc[position], enriched.iloc[position - 1], ticker_meta)
        if scored["condition_classification"] == "NEUTRAL": continue
        record = {key: scored[key] for key in ("region", "trend_context", "condition_classification", "actionable_candidate")}
        record["ticker"] = ticker_meta["ticker"]
        record["condition_date"] = enriched.index[position].date().isoformat()
        for horizon in (1, 3, 5, 10, 20):
            if position + horizon < len(enriched):
                future = enriched.Close.iloc[position + 1:position + horizon + 1]
                base = float(enriched.Close.iloc[position])
                record[f"return_{horizon}d"] = float(future.iloc[-1]) / base - 1
                record[f"mae_{horizon}d"] = float(future.min()) / base - 1
                record[f"mfe_{horizon}d"] = float(future.max()) / base - 1
            else:
                record[f"return_{horizon}d"] = record[f"mae_{horizon}d"] = record[f"mfe_{horizon}d"] = np.nan
        rows.append(record)
    return rows


def summarize_forward_returns(records: pd.DataFrame) -> pd.DataFrame:
    columns = ["region", "trend_context", "condition_classification", "actionable_candidate", "horizon_days", "observations", "mean_return", "median_return", "positive_return_rate", "mean_max_adverse_excursion", "mean_max_favourable_excursion"]
    if records.empty:
        return pd.DataFrame(columns=columns)
    output: list[dict] = []
    groups = records.groupby(["region", "trend_context", "condition_classification", "actionable_candidate"], dropna=False)
    for keys, group in groups:
        for horizon in (1, 3, 5, 10, 20):
            values = group[f"return_{horizon}d"].dropna()
            if values.empty:
                continue
            output.append(dict(zip(columns[:4], keys)) | {
                "horizon_days": horizon, "observations": len(values), "mean_return": values.mean(),
                "median_return": values.median(), "positive_return_rate": (values > 0).mean(),
                "mean_max_adverse_excursion": group.loc[values.index, f"mae_{horizon}d"].mean(),
                "mean_max_favourable_excursion": group.loc[values.index, f"mfe_{horizon}d"].mean(),
            })
    return pd.DataFrame(output, columns=columns)
