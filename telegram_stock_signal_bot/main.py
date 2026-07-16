from __future__ import annotations

import argparse
import sys

import pandas as pd

import config
from src.analysis_browser import format_analysed_stocks, format_stock_analysis, get_stock_analysis, list_analysed_stocks, normalize_requested_ticker
from src.dev_reloader import run_bot_with_reload
from src.holdings import add_holding, clear_holdings, list_holdings, remove_holding, update_holding
from src.scheduler import run_scheduler
from src.signal_engine import run_daily_analysis
from src.storage import load_output_csv
from src.telegram_bot import run_bot
from src.trade_status import analyze_trade_statuses, format_trade_status
from src.utils import ensure_directories
from src.watchlist_fetcher import refresh_top_watchlists


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Telegram stock signal generator for Malaysia and US markets.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    analyze = subparsers.add_parser("analyze", help="Run daily stock signal analysis.")
    analyze.add_argument("--markets", nargs="+", default=config.REGIONS, choices=config.REGIONS)
    analyze.add_argument("--strategies", nargs="+", default=config.SELECTED_STRATEGIES)
    analyze.add_argument("--refresh-data", action="store_true")
    analyze.add_argument("--no-cache", action="store_true")
    analyze.add_argument("--top-n", type=int, default=config.DEFAULT_TOP_N)
    analyze.add_argument("--send-telegram", action="store_true")
    analyze.add_argument("--dry-run", action="store_true")

    bot = subparsers.add_parser("bot", help="Run Telegram bot command listener.")
    bot.add_argument("--reload", action="store_true", help="Restart the bot automatically when source files change.")
    bot.add_argument("--reload-interval", type=float, default=0.75, help="File-watch interval in seconds.")
    subparsers.add_parser("schedule", help="Run the built-in daily scheduler.")
    subparsers.add_parser("signals", help="Print latest saved signals.")
    subparsers.add_parser("analysed-stocks", help="List stocks from the latest saved analysis.")
    stock_analysis = subparsers.add_parser("stock-analysis", help="Show full saved analysis for one ticker.")
    stock_analysis.add_argument("ticker")
    conditions = subparsers.add_parser("market-conditions", help="Print latest overbought/oversold conditions.")
    conditions.add_argument("--state", choices=["oversold", "overbought", "all"], default="all")
    conditions.add_argument("--market", choices=config.REGIONS)
    conditions.add_argument("--top-n", type=int, default=config.DEFAULT_TOP_N)
    refresh = subparsers.add_parser("refresh-watchlists", help="Fetch top market-cap watchlists.")
    refresh.add_argument("--top-n", type=int, default=config.DEFAULT_WATCHLIST_TOP_N)

    holdings = subparsers.add_parser("holdings", help="Manage saved holdings.")
    holdings_sub = holdings.add_subparsers(dest="holdings_command", required=True)
    holdings_sub.add_parser("list", help="List holdings.")
    add = holdings_sub.add_parser("add", help="Add or replace a holding.")
    add.add_argument("ticker")
    add.add_argument("market", choices=config.REGIONS)
    add.add_argument("quantity", type=float)
    add.add_argument("average_price", type=float)
    add.add_argument("--notes", default="")
    remove = holdings_sub.add_parser("remove", help="Remove a holding.")
    remove.add_argument("ticker")
    update = holdings_sub.add_parser("update", help="Update quantity and average price.")
    update.add_argument("ticker")
    update.add_argument("quantity", type=float)
    update.add_argument("average_price", type=float)
    holdings_sub.add_parser("clear", help="Remove all holdings.")
    holdings_analyze = holdings_sub.add_parser("analyze", help="Show present status of saved trades.")
    holdings_analyze.add_argument("ticker", nargs="?")
    return parser


def _print_dataframe(frame: pd.DataFrame, title: str, limit: int = 20) -> None:
    print(title)
    if frame.empty:
        print("No rows found.")
        return
    print(frame.head(limit).to_string(index=False))


def handle_holdings(args: argparse.Namespace) -> int:
    command = args.holdings_command
    if command == "add":
        add_holding(args.ticker, args.market, args.quantity, args.average_price, notes=args.notes)
        print(f"Added holding: {args.ticker.upper()}")
    elif command == "remove":
        removed = remove_holding(args.ticker)
        print("Removed." if removed else "Holding not found.")
    elif command == "update":
        updated = update_holding(args.ticker, args.quantity, args.average_price)
        print("Updated." if updated else "Holding not found.")
    elif command == "clear":
        clear_holdings()
        print("All holdings cleared.")
    elif command == "list":
        rows = list_holdings()
        if not rows:
            print("No holdings saved.")
        else:
            _print_dataframe(pd.DataFrame(rows), "Holdings")
    elif command == "analyze":
        try:
            requested_ticker = normalize_requested_ticker(args.ticker) if args.ticker else None
        except ValueError as exc:
            print(exc)
            return 2
        signals = load_output_csv("latest_signals.csv")
        conditions = load_output_csv("overbought_oversold.csv")
        holdings = list_holdings()
        if not holdings:
            print("No holdings saved. Add one with python main.py holdings add TICKER MARKET QTY PRICE.")
            return 0
        try:
            reports = analyze_trade_statuses(
                holdings, signals, conditions, args.ticker,
            )
        except ValueError as exc:
            print(exc)
            return 2
        if not reports:
            print(f"Ticker {args.ticker.strip().upper()} is not in your saved holdings.")
            return 1
        print("\n\n".join(format_trade_status(report) for report in reports))
    return 0


def handle_signals() -> int:
    latest = load_output_csv("latest_signals.csv")
    if latest.empty:
        print("No latest signals found. Run python main.py analyze first.")
        return 0
    latest = latest.sort_values("score", ascending=False)
    columns = ["ticker", "region", "strategy", "latest_signal", "decision_label", "score", "latest_signal_date"]
    _print_dataframe(latest[columns], "Latest signals")
    return 0


def handle_market_conditions(args: argparse.Namespace) -> int:
    frame = load_output_csv("overbought_oversold.csv")
    if frame.empty:
        print("No market conditions found. Run python main.py analyze first.")
        return 0
    if args.state != "all":
        frame = frame[frame["condition_classification"].str.contains(args.state.upper(), na=False)]
    if args.market:
        frame = frame[frame["region"] == args.market]
    score_column = "oversold_score" if args.state == "oversold" else "overbought_score" if args.state == "overbought" else "condition_confidence"
    frame = frame.sort_values(score_column, ascending=False)
    columns = ["ticker", "company_name", "region", "condition_classification", score_column, "trend_context", "actionable_candidate", "rationale"]
    _print_dataframe(frame[columns], "Market conditions", args.top_n)
    return 0


def handle_analysed_stocks() -> int:
    print(format_analysed_stocks(list_analysed_stocks(load_output_csv("latest_signals.csv"))))
    return 0


def handle_stock_analysis(ticker: str) -> int:
    signals = load_output_csv("latest_signals.csv")
    if signals.empty:
        print("No saved analysis found. Run python main.py analyze first.")
        return 0
    try:
        detail = get_stock_analysis(signals, load_output_csv("overbought_oversold.csv"), ticker)
    except ValueError as exc:
        print(exc)
        return 2
    if detail is None:
        print(f"Ticker {ticker.strip().upper()} was not analysed in the latest run.")
        return 1
    print(format_stock_analysis(detail))
    return 0


def main(argv: list[str] | None = None) -> int:
    ensure_directories()
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "analyze":
        summary = run_daily_analysis(
            markets=args.markets,
            strategies=args.strategies,
            refresh_data=args.refresh_data,
            use_cache=not args.no_cache,
            top_n=args.top_n,
            send_telegram=args.send_telegram,
            dry_run=args.dry_run,
        )
        print("Analysis complete.")
        print(f"Stocks analyzed: {summary['stocks_analyzed']} of {summary['stocks_requested']}")
        print(f"Strong Buy candidates: {summary['strong_buy_count']}")
        print(f"Holdings alerts: {summary['holdings_alert_count']}")
        print("Outputs saved in outputs/.")
        return 0
    if args.command == "holdings":
        return handle_holdings(args)
    if args.command == "signals":
        return handle_signals()
    if args.command == "analysed-stocks":
        return handle_analysed_stocks()
    if args.command == "stock-analysis":
        return handle_stock_analysis(args.ticker)
    if args.command == "market-conditions":
        return handle_market_conditions(args)
    if args.command == "refresh-watchlists":
        counts = refresh_top_watchlists(args.top_n)
        print(f"Updated watchlists: Malaysia={counts['Malaysia']}, US={counts['US']}")
        return 0
    if args.command == "bot":
        if args.reload:
            if args.reload_interval <= 0:
                parser.error("--reload-interval must be greater than zero")
            return run_bot_with_reload(config.BASE_DIR, args.reload_interval)
        run_bot()
        return 0
    if args.command == "schedule":
        run_scheduler()
        return 0
    parser.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
