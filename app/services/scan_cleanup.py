"""Remove stale scans transactionally, then drain durable storage deletion jobs."""

import logging
import time
from datetime import datetime, timedelta, timezone

from sqlalchemy.exc import SQLAlchemyError

from app.extensions import db
from app.models.learning import PendingStorageDeletion
from app.repositories.graph_repository import GraphRepository
from app.services.storage_service import StorageService
from app.utils.datetime_utils import utc_now

logger = logging.getLogger(__name__)
SCAN_TTL = timedelta(hours=24)
CLEANUP_TIMEZONE = timezone(timedelta(hours=7), "UTC+07:00")


def deadline(scan):
    if scan.status == "COMPLETED":
        return None
    return scan.expires_at or scan.created_at + SCAN_TTL


def expired(scan):
    limit = deadline(scan)
    return limit is not None and limit <= utc_now()


def download_ttl(scan, config):
    limit = deadline(scan)
    if limit is None:
        return None
    remaining = int((limit - utc_now()).total_seconds())
    return min(int(config.get("R2_PRESIGN_DOWNLOAD_EXPIRES_SECONDS", 900)), max(0, remaining))


def enqueue_deletions(keys):
    for key in set(keys):
        if key and key != "pending":
            db.session.add(PendingStorageDeletion(storage_key=key))


def drain_deletions(config, keys=None):
    """Run after the scan transaction commits. R2 deletes can safely be replayed."""
    try:
        while True:
            query = PendingStorageDeletion.query.filter(PendingStorageDeletion.next_attempt_at <= utc_now())
            if keys is not None:
                query = query.filter(PendingStorageDeletion.storage_key.in_(keys))
            jobs = (query.order_by(PendingStorageDeletion.next_attempt_at)
                    .limit(100).with_for_update(skip_locked=True).all())
            if not jobs:
                db.session.commit()
                return
            batch = [job.storage_key for job in jobs]
            try:
                failed = StorageService.delete_objects(config, batch)
            except Exception:
                logger.warning("Storage deletion failed, scheduling retry")
                failed = set(batch)
            for job in jobs:
                if job.storage_key in failed:
                    job.attempts += 1
                    job.next_attempt_at = utc_now() + timedelta(minutes=min(60, 2 ** min(6, job.attempts)))
                else:
                    db.session.delete(job)
            db.session.commit()
            if len(jobs) < 100:
                return
    except SQLAlchemyError:
        db.session.rollback()
        logger.exception("Storage deletion queue unavailable. Pending jobs will be retried")


def cleanup_scans(config):
    now = utc_now()
    while True:
        scans = GraphRepository.list_stale_unfinished_scans(now, now - SCAN_TTL)
        enqueue_deletions([scan.storage_key for scan in scans])
        for scan in scans:
            GraphRepository.delete_scan(scan)
        db.session.commit()
        if len(scans) < 100:
            break
    drain_deletions(config)


def _midnight(now: datetime) -> datetime:
    return now.astimezone(CLEANUP_TIMEZONE).replace(hour=0, minute=0, second=0, microsecond=0)


def cleanup_worker(app) -> None:
    """Run at Vietnam midnight. Keep expiry checks in UTC and independent of the schedule."""
    now = utc_now()
    run_at = _midnight(now)
    if now > run_at:
        run_at += timedelta(days=1)
    while True:
        remaining = (run_at - utc_now()).total_seconds()
        if remaining > 0:
            time.sleep(remaining)
            continue
        try:
            with app.app_context():
                cleanup_scans(app.config)
        except Exception:
            logger.exception("Scan cleanup failed. Next run at midnight UTC+07:00")
        # Recalculate from the calendar so cleanup duration never shifts the next run.
        run_at = _midnight(utc_now()) + timedelta(days=1)
