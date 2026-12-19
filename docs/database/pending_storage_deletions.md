# Table: pending_storage_deletions

## Metadata

| Property | Value |
| --- | --- |
| Physical table | `public.pending_storage_deletions` |
| Purpose | Retry Cloudflare R2 deletes after the database transaction commits |
| Model | `PendingStorageDeletion` in `app/models/learning.py` |
| Migration | `0006_scan_previews` |
| Owner | Scan cleanup worker |

## Columns

| Column | SQL type | Nullable | Default | Meaning |
| --- | --- | --- | --- | --- |
| storage_key | TEXT | No | None | Unique object path, primary key |
| created_at | TIMESTAMPTZ | No | Application UTC now | Job creation |
| attempts | INTEGER | No | 0 | Failed attempts |
| next_attempt_at | TIMESTAMPTZ | No | Application UTC now | Earliest retry |

## Constraints, references and indexes

The primary key is the original server-generated R2 key. There are no inbound or
outbound foreign keys. Jobs must survive removal of [document_scans](document_scans.md)
and [subjects](subjects.md). Index `idx_storage_deletions_due` covers `next_attempt_at`.

## Lifecycle

The backend queues each key in the deletion transaction. After commit it attempts deletion.
Workers lock due rows with SKIP LOCKED, delete successful jobs, and reschedule failed keys
with exponential backoff capped at one hour. Missing objects can be deleted again safely.
The queue contains no signed URLs or document content.
