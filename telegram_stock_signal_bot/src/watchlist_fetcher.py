from __future__ import annotations

import csv
import html
import logging
import re
import time
import urllib.parse

import requests

import config
from src.universe import REQUIRED_COLUMNS, watchlist_path
from src.utils import ensure_directories

logger = logging.getLogger(__name__)

USER_AGENT = "Mozilla/5.0 (compatible; TelegramStockSignalBot/1.0)"

US_MARKET_CAP_URL = "https://companiesmarketcap.com/usa/largest-companies-in-the-usa-by-market-cap/"
TRADINGVIEW_MY_SCAN_URL = "https://scanner.tradingview.com/malaysia/scan"
YAHOO_SEARCH_URL = "https://query1.finance.yahoo.com/v1/finance/search"


def _request_get(url: str, **kwargs) -> requests.Response:
    headers = kwargs.pop("headers", {})
    headers.setdefault("User-Agent", USER_AGENT)
    response = requests.get(url, headers=headers, timeout=kwargs.pop("timeout", 30), **kwargs)
    response.raise_for_status()
    return response


def fetch_us_top_companies(limit: int = 100) -> list[dict]:
    response = _request_get(US_MARKET_CAP_URL)
    rows: list[dict] = []
    for table_row in re.findall(r"<tr>(.*?)</tr>", response.text, flags=re.S):
        rank_match = re.search(r'class="rank-td td-right" data-sort="(\d+)"', table_row)
        name_match = re.search(r'<div class="company-name">(.*?)</div>', table_row, flags=re.S)
        ticker_match = re.search(r'<div class="company-code">(.*?)</div>', table_row, flags=re.S)
        if not (rank_match and name_match and ticker_match):
            continue
        company_name = html.unescape(re.sub("<.*?>", "", name_match.group(1))).strip()
        ticker = html.unescape(re.sub("<.*?>", "", ticker_match.group(1))).strip().replace("\n", "")
        if ticker == "SPCX":
            logger.info("Skipping SpaceX/SPCX because it is not a normal public yfinance equity.")
            continue
        rows.append(
            {
                "ticker": ticker,
                "company_name": company_name,
                "region": "US",
                "sector": "Large Cap",
            }
        )
        if len(rows) >= limit:
            break
    return rows


def fetch_tradingview_malaysia_large_caps(range_size: int = 90) -> list[dict]:
    payload = {
        "filter": [{"left": "type", "operation": "equal", "right": "stock"}],
        "options": {"lang": "en"},
        "markets": ["malaysia"],
        "symbols": {"query": {"types": []}, "tickers": []},
        "columns": ["name", "description", "market_cap_basic", "sector", "exchange"],
        "sort": {"sortBy": "market_cap_basic", "sortOrder": "desc"},
        "range": [0, range_size],
    }
    response = requests.post(
        TRADINGVIEW_MY_SCAN_URL,
        json=payload,
        headers={"User-Agent": USER_AGENT},
        timeout=30,
    )
    response.raise_for_status()
    rows: list[dict] = []
    for item in response.json().get("data", []):
        symbol, description, _, sector, exchange = item["d"]
        if exchange != "MYX":
            continue
        rows.append(
            {
                "symbol": symbol,
                "description": description,
                "sector": sector or "Large Cap",
            }
        )
    return rows


def _search_queries(company_name: str, tradingview_symbol: str | None = None) -> list[str]:
    normalized = (
        company_name.replace("Bhd.", "Berhad")
        .replace("Bhd", "Berhad")
        .replace("Corp.", "Corporation")
        .replace("M) Berhad", "M) Berhad")
    )
    without_berhad = re.sub(r"\s+Berhad\.?$", "", normalized, flags=re.I).strip()
    queries = [normalized, company_name, without_berhad]
    if tradingview_symbol:
        queries.append(tradingview_symbol)
    seen: set[str] = set()
    return [query for query in queries if query and not (query in seen or seen.add(query))]


def yahoo_search_kl_symbol(company_name: str, tradingview_symbol: str | None = None) -> str | None:
    for query in _search_queries(company_name, tradingview_symbol):
        params = {
            "q": query,
            "quotesCount": 10,
            "newsCount": 0,
        }
        url = f"{YAHOO_SEARCH_URL}?{urllib.parse.urlencode(params)}"
        try:
            response = _request_get(url, timeout=20)
            quotes = response.json().get("quotes", [])
        except Exception as exc:
            logger.warning("Yahoo search failed for %s: %s", query, exc)
            continue
        for quote in quotes:
            symbol = str(quote.get("symbol", ""))
            if quote.get("exchange") == "KLS" and symbol.endswith(".KL"):
                return symbol.upper()
    return None


def fetch_malaysia_top_companies(limit: int = 100) -> list[dict]:
    tradingview_rows = fetch_tradingview_malaysia_large_caps(range_size=max(limit + 40, 90))
    rows: list[dict] = []
    seen: set[str] = set()
    for item in tradingview_rows:
        ticker = yahoo_search_kl_symbol(item["description"], item["symbol"])
        time.sleep(0.08)
        if not ticker or ticker in seen:
            logger.info("Skipping Malaysia symbol without Yahoo .KL mapping: %s", item["description"])
            continue
        rows.append(
            {
                "ticker": ticker,
                "company_name": item["description"],
                "region": "Malaysia",
                "sector": item["sector"],
            }
        )
        seen.add(ticker)
        if len(rows) >= limit:
            break
    return rows


def write_watchlist(region: str, rows: list[dict]) -> None:
    ensure_directories()
    path = watchlist_path(region)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=REQUIRED_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)


def refresh_top_watchlists(top_n: int = 100) -> dict:
    us_rows = fetch_us_top_companies(top_n)
    malaysia_rows = fetch_malaysia_top_companies(top_n)
    write_watchlist("US", us_rows)
    write_watchlist("Malaysia", malaysia_rows)
    return {
        "US": len(us_rows),
        "Malaysia": len(malaysia_rows),
        "sources": {
            "US": US_MARKET_CAP_URL,
            "Malaysia": TRADINGVIEW_MY_SCAN_URL,
        },
    }
