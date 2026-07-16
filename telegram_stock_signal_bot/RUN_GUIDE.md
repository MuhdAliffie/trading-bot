# Run Guide

This guide explains how to run the Telegram Stock Signal Bot from a fresh checkout on Windows PowerShell.

The bot analyzes Malaysia and US stock watchlists, writes signal CSV files, can track your holdings, and can optionally send summaries to Telegram. It does not place trades.

## 1. Open the Project

From PowerShell:

```powershell
cd C:\Users\alifie\Documents\Project\trading-bot
cd .\telegram_stock_signal_bot
```

All commands below assume you are inside:

```text
C:\Users\alifie\Documents\Project\trading-bot\telegram_stock_signal_bot
```

## 2. Create or Activate Python Environment

This checkout already has a virtual environment in the parent folder:

```powershell
..\venv\Scripts\Activate.ps1
```

If PowerShell blocks activation, allow it for the current terminal only:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
..\venv\Scripts\Activate.ps1
```

If the `venv` folder does not exist, create it from the parent project folder:

```powershell
cd ..
python -m venv venv
.\venv\Scripts\Activate.ps1
cd .\telegram_stock_signal_bot
```

Install dependencies:

```powershell
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

## 3. Configure `.env`

Create your local environment file:

```powershell
Copy-Item .env.example .env
notepad .env
```

For a local dry run, you can leave Telegram values blank.

To send Telegram messages, set:

```text
TELEGRAM_BOT_TOKEN=your_bot_token
TELEGRAM_CHAT_ID=your_chat_id
```

Create a bot by messaging `@BotFather` in Telegram and using `/newbot`. To find your chat ID, send your bot a message, then open this URL in a browser after replacing `YOUR_TOKEN`:

```text
https://api.telegram.org/botYOUR_TOKEN/getUpdates
```

Copy the `chat.id` value into `.env`.

## 4. Confirm the CLI Works

```powershell
python main.py --help
```

You should see commands such as `analyze`, `bot`, `schedule`, `signals`, `refresh-watchlists`, and `holdings`.

If you see `ModuleNotFoundError: No module named 'pandas'`, activate the virtual environment and run the dependency install command again.

## 5. Run a Safe Test Analysis

Use dry-run mode first. This avoids live price downloads and uses deterministic synthetic data:

```powershell
python main.py analyze --markets US --dry-run
```

A successful run prints:

```text
Analysis complete.
Outputs saved in outputs/.
```

The generated files are:

```text
outputs/latest_signals.csv
outputs/strong_signals.csv
outputs/holdings_alerts.csv
outputs/overbought_oversold.csv
outputs/market_condition_evaluation.csv
outputs/run_summary.json
```

## 6. Run a Real Analysis

Real analysis downloads price data with `yfinance`, so it needs internet access:

```powershell
python main.py analyze --markets Malaysia US
```

Analyze only one market:

```powershell
python main.py analyze --markets US
python main.py analyze --markets Malaysia
```

Refresh cached price data:

```powershell
python main.py analyze --markets Malaysia US --refresh-data
```

Ignore the cache for this run:

```powershell
python main.py analyze --markets Malaysia US --no-cache
```

Send the summary to Telegram after the run:

```powershell
python main.py analyze --markets Malaysia US --send-telegram
```

## 7. Manage Watchlists

The bot analyzes the rows in these files:

```text
data/universe/malaysia_watchlist.csv
data/universe/us_watchlist.csv
```

Each row must use:

```text
ticker,company_name,region,sector
```

Examples:

```text
AAPL,Apple,US,Technology
1155.KL,Malayan Banking,Malaysia,Financials
```

To replace the watchlists with top market-cap lists from online sources:

```powershell
python main.py refresh-watchlists --top-n 100
```

After refreshing, run analysis again:

```powershell
python main.py analyze --markets Malaysia US
```

Note: `analyze` reads all rows currently saved in the watchlist CSVs. The `--top-n` option is mainly used by `refresh-watchlists` and Telegram summary display size.

## 8. Manage Holdings

Add holdings so the bot can produce sell or risk alerts:

```powershell
python main.py holdings add AAPL US 10 190.50
python main.py holdings add 1155.KL Malaysia 1000 10.20
```

List holdings:

```powershell
python main.py holdings list
```

Review all current trades using the latest saved analysis, or select one holding:

```powershell
python main.py holdings analyze
python main.py holdings analyze AAPL
```

In Telegram, use `/tradestatus` or `/tradestatus AAPL`. These commands are read-only and do not refresh market data or place trades. Run `python main.py analyze --markets Malaysia US` first when you need current saved results for both markets.

Update a holding:

```powershell
python main.py holdings update AAPL 12 188.00
```

Remove a holding:

```powershell
python main.py holdings remove AAPL
```

Clear all holdings:

```powershell
python main.py holdings clear
```

Holdings are stored locally under `data/state/`.

## 9. View Latest Signals

After running analysis:

```powershell
python main.py signals
```

For full results, open the CSV files in `outputs/`.

List every stock in the latest saved run or inspect one without downloading data again:

```powershell
python main.py analysed-stocks
python main.py stock-analysis AAPL
python main.py stock-analysis 1155.KL
```

In Telegram, `/analysedstocks` presents company buttons with Previous/Next pagination. Filter them with `/analysedstocks Malaysia` or `/analysedstocks US`. If only one market appears, the latest saved run only contains that market; refresh both with:

```powershell
python main.py analyze --markets Malaysia US
```

View daily overbought/oversold conditions separately from trading signals:

```powershell
python main.py market-conditions
python main.py market-conditions --state oversold --market Malaysia --top-n 10
python main.py market-conditions --state overbought --market US --top-n 10
```

These are market conditions, not automatic BUY or SELL instructions. `REVERSAL_CONFIRMED` means at least two independent indicator families support the condition and at least one directionally appropriate exit event occurred. Review `trend_context`, `risk_warnings`, and `rationale` before making any decision.

## 10. Run the Telegram Bot Listener

After setting `TELEGRAM_BOT_TOKEN` in `.env`:

```powershell
python main.py bot
```

The bot uses polling and keeps running until you press `Ctrl+C`.

During development, enable automatic restart:

```powershell
python main.py bot --reload
```

The reloader watches `main.py`, `config.py`, `.env`, and Python files under `src/`. Saving a change restarts the bot; press `Ctrl+C` once to stop everything.

Useful Telegram commands:

```text
/start
/help
/holdings
/addholding AAPL US 10 190.50
/removeholding AAPL
/signals
/signalsmy
/signalsus
/strongbuy
/strongbuymy
/strongbuyus
/sellalerts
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

## 11. Run the Built-In Scheduler

Start the scheduler:

```powershell
python main.py schedule
```

Default schedule values are read from `.env`:

```text
RUN_MALAYSIA_AFTER_CLOSE_TIME=18:30
RUN_US_AFTER_CLOSE_TIME=06:30
TIMEZONE=Asia/Kuala_Lumpur
```

The scheduler keeps running in the terminal. To stop it, press `Ctrl+C`.

For a machine that should run unattended, use Windows Task Scheduler to run:

```powershell
python main.py analyze --markets Malaysia US --send-telegram
```

Set the task's working directory to:

```text
C:\Users\alifie\Documents\Project\trading-bot\telegram_stock_signal_bot
```

## 12. Run Tests

```powershell
python -m pytest -q
```

Expected result:

```text
14 passed
```

## Troubleshooting

`ModuleNotFoundError: No module named 'pandas'`

Activate the virtual environment and reinstall dependencies:

```powershell
..\venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

`TELEGRAM_BOT_TOKEN is not configured`

Copy `.env.example` to `.env`, then add your Telegram token.

No Telegram message is sent

Check both `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID`, send your bot a message first, then retry:

```powershell
python main.py analyze --markets US --send-telegram
```

Slow or failed live analysis

Live analysis depends on internet access and external market data providers. Try:

```powershell
python main.py analyze --markets US --dry-run
python main.py analyze --markets US --refresh-data
```

Too many stocks are analyzed

Edit the watchlist CSV files directly, or refresh them with a smaller limit:

```powershell
python main.py refresh-watchlists --top-n 10
```

Then run analysis again.
