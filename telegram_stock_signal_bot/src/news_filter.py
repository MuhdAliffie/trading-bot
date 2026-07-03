from __future__ import annotations

import logging

import pandas as pd

import config

logger = logging.getLogger(__name__)


def collect_news(tickers: list[str], market: str) -> pd.DataFrame:
    if config.ENABLE_NEWS_FILTER:
        logger.warning("News filter is enabled but no news provider is configured yet.")
    return pd.DataFrame(columns=["ticker", "headline", "published_at", "source", "sentiment"])


def score_news(news_df: pd.DataFrame) -> pd.DataFrame:
    if news_df.empty:
        return news_df.assign(news_score=[])
    output = news_df.copy()
    output["news_score"] = 0
    return output


def apply_news_filter(signals_df: pd.DataFrame, news_df: pd.DataFrame) -> pd.DataFrame:
    if not config.ENABLE_NEWS_FILTER or news_df.empty:
        return signals_df
    logger.warning("News filter requested but not implemented; continuing without changes.")
    return signals_df

