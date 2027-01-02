"""The one scheduler the server and the desktop app both start."""
from datetime import datetime, timedelta, timezone

from dora_api import jobs


_start = jobs.BackgroundScheduler.start


def test__start_scheduler__CleanupNow__RunsOnlyTheCleanupsStraightAway(monkeypatch):
    monkeypatch.setattr(jobs.BackgroundScheduler, "start", lambda self: _start(self, paused=True))
    scheduler = jobs.start_scheduler(cleanup_now=True)
    try:
        soon = datetime.now(timezone.utc) + timedelta(seconds=5)
        due = {job.id for job in scheduler.get_jobs() if job.next_run_time <= soon}
        assert due >= {job.id for job in jobs.JOBS if job.cleanup}
        assert {job.id for job in scheduler.get_jobs()} == {job.id for job in jobs.JOBS}
    finally:
        scheduler.shutdown(wait=False)
