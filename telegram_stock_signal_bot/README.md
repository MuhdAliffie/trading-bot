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
python main.py refresh-watchlists --top-n 100
python main.py analyze --markets Malaysia US --dry-run
python main.py analyze --send-telegram
python main.py bot
python main.py schedule
```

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
/signals-my
/signals-us
/strongbuy
/strongbuymy
/strongbuy-us
/sellalerts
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
/signals-my
/signals-us
/strongbuymy
/strongbuy-us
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
outputs/run_summary.json
```

It does not delete cached price data, SQLite holdings, `.env`, or logs.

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

## Limitations

Signals depend on yfinance data quality and delayed market data. The scoring system is transparent but simple, and news filtering is only a placeholder for future integration. Always review manually in Moomoo before placing any order.
