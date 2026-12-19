from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pytest

from app.extensions import db
from app.models.learning import DocumentScan
from app.services import scan_cleanup
from app.utils.datetime_utils import utc_now
from tests.test_graph import _create_user_headers, client


def test_worker_waits_for_vietnam_midnight_and_does_not_drift_after_failure():
    midnight = datetime(2026, 12, 31, 17, tzinfo=timezone.utc)
    now = midnight - timedelta(hours=10)
    runs = []

    def sleep(seconds):
        nonlocal now
        if len(runs) == 2:
            raise StopIteration
        now += timedelta(seconds=seconds)

    def cleanup(config):
        nonlocal now
        runs.append(now)
        now += timedelta(minutes=7)
        if len(runs) == 1:
            raise RuntimeError("Simulated failure")

    with patch.object(scan_cleanup, "utc_now", side_effect=lambda: now), \
         patch.object(scan_cleanup, "time") as clock, \
         patch.object(scan_cleanup, "cleanup_scans", side_effect=cleanup):
        clock.sleep.side_effect = sleep
        with pytest.raises(StopIteration):
            scan_cleanup.cleanup_worker(MagicMock())

    assert runs == [midnight, midnight + timedelta(days=1)]
    assert clock.sleep.call_count == 3


def test_midnight_worker_only_deletes_expired_drafts_and_their_files(client):
    headers = _create_user_headers(client.application, "midnight", "midnight@example.com")
    sid = client.post("/api/v1/subjects", headers=headers, json={"name": "Cleanup"}).json["data"]["id"]
    midnight = (utc_now() + timedelta(days=1)).replace(hour=17, minute=0, second=0, microsecond=0)
    old = midnight - timedelta(days=2)
    later = midnight + timedelta(seconds=1)
    statuses = ("PENDING", "PROCESSING", "FAILED", "PREVIEW")
    expired = {f"expired-{s}": (s, midnight, old) for s in statuses}
    expired["legacy"] = ("FAILED", None, midnight - timedelta(hours=24))
    keep = {f"valid-{s}": (s, later, old) for s in statuses}
    keep["completed"] = ("COMPLETED", old, old)
    keep["recent-legacy"] = ("PENDING", None, midnight - timedelta(hours=23))
    for key, (status, expiry, created) in {**expired, **keep}.items():
        db.session.add(DocumentScan(subject_id=sid, title=key, storage_key=key, status=status,
                                    expires_at=expiry, created_at=created))
    db.session.commit()

    with patch.object(scan_cleanup, "utc_now", return_value=midnight), \
         patch.object(scan_cleanup, "time") as clock, \
         patch.object(scan_cleanup.StorageService, "delete_objects", return_value=set()) as delete:
        clock.sleep.side_effect = StopIteration
        with pytest.raises(StopIteration):
            scan_cleanup.cleanup_worker(client.application)

    clock.sleep.assert_called_once_with(86400)
    delete.assert_called_once()
    assert set(delete.call_args.args[1]) == set(expired)
    assert {scan.storage_key for scan in DocumentScan.query.all()} == set(keep)
