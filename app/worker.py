"""Separate scheduler process (run exactly ONE instance): daily sync at SYNC_HOUR (Asia/Kolkata)."""
import logging
from apscheduler.schedulers.blocking import BlockingScheduler
from .config import settings
from .main import bootstrap
from .sync import run_sync

logging.basicConfig(level=logging.INFO)
if __name__ == "__main__":
    bootstrap()
    s = BlockingScheduler(timezone="Asia/Kolkata")
    s.add_job(run_sync, "cron", hour=settings.sync_hour, minute=0, max_instances=1, coalesce=True, misfire_grace_time=3600)
    logging.info("Scheduler started: daily sync at %02d:00 IST", settings.sync_hour)
    s.start()
