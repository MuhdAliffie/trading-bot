from __future__ import annotations

import config
from src.signal_engine import run_daily_analysis
from src.utils import parse_hhmm


def _scheduled_run(markets: list[str]) -> None:
    run_daily_analysis(markets=markets, send_telegram=True)


def run_scheduler() -> bool:
    try:
        from apscheduler.schedulers.blocking import BlockingScheduler
        from apscheduler.triggers.cron import CronTrigger
    except ImportError:
        print("APScheduler is not installed. Run pip install -r requirements.txt.")
        print("Windows Task Scheduler example:")
        print("python main.py analyze --markets Malaysia US --send-telegram")
        return False

    scheduler = BlockingScheduler(timezone=config.TIMEZONE)
    my_hour, my_minute = parse_hhmm(config.RUN_MALAYSIA_AFTER_CLOSE_TIME)
    us_hour, us_minute = parse_hhmm(config.RUN_US_AFTER_CLOSE_TIME)
    scheduler.add_job(
        _scheduled_run,
        CronTrigger(hour=my_hour, minute=my_minute, timezone=config.TIMEZONE),
        args=[["Malaysia"]],
        id="malaysia_after_close",
        replace_existing=True,
    )
    scheduler.add_job(
        _scheduled_run,
        CronTrigger(hour=us_hour, minute=us_minute, timezone=config.TIMEZONE),
        args=[["US"]],
        id="us_after_close",
        replace_existing=True,
    )
    print(
        "Scheduler running. "
        f"Malaysia at {config.RUN_MALAYSIA_AFTER_CLOSE_TIME}, "
        f"US at {config.RUN_US_AFTER_CLOSE_TIME} ({config.TIMEZONE})."
    )
    scheduler.start()
    return True

