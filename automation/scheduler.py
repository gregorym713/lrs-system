from __future__ import annotations


def start_scheduler():
    """
    Start the autonomous learning loop.
    Runs once at server startup — stays alive as long as the server runs.
    Fires run_daily_sync() every day at 5:00 PM EST.
    No manual intervention required after this call.
    """
    try:
        from apscheduler.schedulers.background import BackgroundScheduler
        from apscheduler.triggers.cron import CronTrigger
        import pytz
    except ImportError:
        print("[SCHEDULER] apscheduler not installed — run: pip install apscheduler pytz")
        print("[SCHEDULER] Learning loop disabled. Manual sync still available via POST /sync")
        return None

    from automation.daily_sync import run_daily_sync

    scheduler = BackgroundScheduler(timezone=pytz.timezone("America/New_York"))

    scheduler.add_job(
        func=run_daily_sync,
        trigger=CronTrigger(hour=17, minute=0, timezone="America/New_York"),
        id="daily_sync",
        name="LRS Daily Self-Audit",
        replace_existing=True,
    )

    scheduler.start()
    print("[SCHEDULER] Autonomous learning loop active. Fires daily at 5:00 PM EST.")
    return scheduler
