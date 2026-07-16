# Telegram Stock Signal Bot

Practical daily stock signal generator for Malaysia and US stocks. It creates compact signal CSVs, checks your saved holdings for sell/risk alerts, and can send a Telegram summary after analysis finishes.

This project is for research and paper-trading decision support only. It does not place trades and is not financial advice.

## Setup

For a detailed Windows PowerShell walkthrough, see [RUN_GUIDE.md](RUN_GUIDE.md).

```bash
pip install -r requirements.txt
cp .env.example .env
```

Edit `.env` and add your Telegram values:

```text
TELEGRAM_BOT_TOKEN=
TELEGRAM_CHAT_ID=
```

Create a Telegram bot by messaging `@BotFather`, use `/newbot`, and copy the token into `.env`. To get your chat ID, send a message to your bot, then open:

```text
https://api.telegram.org/botYOUR_TOKEN/getUpdates
```

Copy the `chat.id` value into `.env`.

## Watchlists

Edit these files to control the stocks analyzed:

```text
data/universe/malaysia_watchlist.csv
data/universe/us_watchlist.csv
```

Each file uses:

```text
ticker,company_name,region,sector
```

Malaysia tickers should use yfinance-compatible Bursa symbols such as `1155.KL`. US tickers use normal symbols such as `AAPL`.

## Common Commands

```bash
python main.py holdings add AAPL US 10 190.50
python main.py holdings list
python main.py holdings analyze
python main.py holdings analyze AAPL
python main.py refresh-watchlists --top-n 100
python main.py analyze --markets Malaysia US --dry-run
python main.py analyze --send-telegram
python main.py bot
python main.py schedule
```

For development, run the Telegram bot with automatic restart enabled:

```bash
python main.py bot --reload
```

Saving `main.py`, `config.py`, `.env`, or any Python file under `src/` restarts the bot automatically. Press `Ctrl+C` once to stop both the reloader and the bot.

Use `--dry-run` to test the full pipeline with deterministic synthetic OHLCV data and no network download.

## CLI

```bash
python main.py analyze
python main.py analyze --markets US --strategies Supertrend MACD VWAP --top-n 5
python main.py analyze --markets Malaysia US --send-telegram
python main.py analyze --refresh-data
python main.py analyze --no-cache
python main.py refresh-watchlists --top-n 100
python main.py holdings add 1155.KL Malaysia 1000 10.20
python main.py holdings remove AAPL
python main.py signals
python main.py analysed-stocks
python main.py stock-analysis AAPL
python main.py stock-analysis 1155.KL
python main.py market-conditions --state oversold --market Malaysia --top-n 10
```

## Telegram Bot Commands

```text
/start
/help
/holdings
/addholding TICKER MARKET QTY AVG_PRICE
/removeholding TICKER
/updateholding TICKER QTY AVG_PRICE
/clearholdings
/signals
/signalsmy
/signalsus
/strongbuy
/strongbuymy
/strongbuyus
/sellalerts
/tradestatus
/tradestatus AAPL
/analysedstocks
/stockanalysis AAPL
/oversold
/oversoldmy
/oversoldus
/overbought
/overboughtmy
/overboughtus
/readguide
/analysismethod
/updateuniverse
/analyze
/status
```

Examples:

```text
/addholding AAPL US 10 190.50
/addholding 1155.KL Malaysia 1000 10.20
/removeholding AAPL
/analyze
/signalsmy
/signalsus
/strongbuymy
/strongbuyus
/readguide
/analysismethod
/updateuniverse
```

## Outputs

Each analysis clears old daily signal outputs only, then writes:

```text
outputs/latest_signals.csv
outputs/strong_signals.csv
outputs/holdings_alerts.csv
outputs/overbought_oversold.csv
outputs/market_condition_evaluation.csv
outputs/run_summary.json
```

It does not delete cached price data, SQLite holdings, `.env`, or logs.

## Browse the Latest Analysis

These commands read the latest saved CSV outputs and never download or re-analyse a stock:

```bash
python main.py analysed-stocks
python main.py stock-analysis AAPL
python main.py stock-analysis 1155.KL
```

The list shows each ticker once with its company, market, latest saved price, highest-scoring strategy result, and score. Ticker lookup is case-insensitive. In Telegram, `/analysedstocks` shows paginated company buttons; tap one to open its full report. Use `/analysedstocks Malaysia` or `/analysedstocks US` to filter the chooser, or `/stockanalysis TICKER` to open a ticker directly. Only markets in the latest saved run are available, so run `python main.py analyze --markets Malaysia US` when both are required. The detailed report combines every saved strategy row with overbought/oversold indicators, trend context, confirmations, rationale, and risk warnings when available.

## Current Trade Status

Use the existing holdings database and latest saved analysis to review every open position without downloading data again:

```bash
python main.py holdings analyze
python main.py holdings analyze AAPL
```

Telegram equivalents are `/tradestatus` and `/tradestatus AAPL`. Reports include position value, unrealised P/L in USD or MYR, strategy states, trend, condition, risks, and an explainable review status.

Status rules are deliberately conservative. `BUY_MORE_CANDIDATE` requires an actionable oversold reversal, bullish core trend, at least two recent buy signals, score 70+, and acceptable loss. `TAKE_PARTIAL_PROFIT` requires profit of at least 15%, weakening trend evidence, and bearish reversal confirmation—not overbought status alone. `SELL_REVIEW` requires at least three bearish core trend states and two recent sell signals. `STOP_LOSS_WARNING` requires a loss of at least 10%, at least three bearish core trend states, and a recent sell. Stale, missing, or insufficient data produces `INSUFFICIENT_DATA`; lesser concerns produce `WATCH_CLOSELY`; otherwise the result is `HOLD`.

News is reported as unavailable because the current news module has no configured provider. No status automatically places, adds to, reduces, or closes a trade.

## Scheduling

Built-in scheduler:

```bash
python main.py schedule
```

Default schedule values in `.env`:

```text
RUN_MALAYSIA_AFTER_CLOSE_TIME=18:30
RUN_US_AFTER_CLOSE_TIME=06:30
TIMEZONE=Asia/Kuala_Lumpur
```

You can also use Windows Task Scheduler to run:

```bash
python main.py analyze --markets Malaysia US --send-telegram
```

## Strategy Set

Default strategies:

```text
Supertrend, EMA_Crossover, Donchian_Channel, ATR_Breakout, VWAP, MACD
```

Change them in `.env` with `SELECTED_STRATEGIES` or pass `--strategies` on the CLI.

## Overbought and Oversold Conditions

The daily analysis also evaluates RSI(14), Stochastic (14,3,3), Williams %R(14), Bollinger Bands (20,2), and MFI(14, when usable volume exists). These describe a condition, not an automatic trade: oversold can keep falling and overbought can keep rising.

The composite keeps `oversold_score` and `overbought_score` separate. Independent indicator-family evidence creates the condition score; bullish and bearish reversal events are tracked separately. A reversal-confirmed candidate requires a score of at least 50, at least two independent families, at least one directionally correct confirmation, no critical data warning, and trend context from EMA, MACD, and rolling VWAP. Scores of 70+ are strong. Settings are configurable in `.env.example`.

Use `python main.py market-conditions` or the Telegram condition commands after `/analyze`. Historical research summaries report 1, 3, 5, 10, and 20-day forward returns by market, trend, classification, and confirmation status. Forward prices are evaluation-only and never generate the original condition.

## Limitations

Signals depend on yfinance data quality and delayed daily market data. Oscillators can remain extreme in persistent trends, MFI is unavailable when volume is missing/unusable, and historical samples can be small. The scoring system is transparent but simple, and news filtering is only a placeholder for future integration. Always review manually with your broker before placing any order.
