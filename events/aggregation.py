"""
Aggregation service.
Designed to be called from management command or background task.
Fully idempotent — safe to re-run at any time.
"""
from datetime import datetime, timezone
from typing import Optional

from django.db import transaction

from .models import Event, Aggregate


def _floor_to_bucket(dt: datetime, bucket_size: str) -> datetime:
    if bucket_size == "minute":
        return dt.replace(second=0, microsecond=0, tzinfo=dt.tzinfo)
    elif bucket_size == "hour":
        return dt.replace(minute=0, second=0, microsecond=0, tzinfo=dt.tzinfo)
    raise ValueError(f"Unknown bucket_size: {bucket_size}")


def run_aggregation(
    tenant_id: str,
    bucket_size: str = "hour",
    from_dt: Optional[datetime] = None,
    to_dt: Optional[datetime] = None,
) -> int:
    """
    Incrementally aggregate events for a tenant.
    Returns number of buckets written/updated.
    """
    if bucket_size not in ("minute", "hour"):
        raise ValueError("bucket_size must be 'minute' or 'hour'")

    qs = Event.objects.filter(tenant_id=tenant_id)
    if from_dt:
        qs = qs.filter(timestamp__gte=from_dt)
    if to_dt:
        qs = qs.filter(timestamp__lte=to_dt)

    # Group in Python (small incremental windows) — production: use DB GROUP BY
    buckets: dict[tuple, dict] = {}
    for e in qs.iterator(chunk_size=1000):
        b_start = _floor_to_bucket(e.timestamp, bucket_size)
        key = (e.tenant_id, b_start, bucket_size, e.source, e.event_type)
        if key not in buckets:
            buckets[key] = {"count": 0, "first_seen": e.timestamp, "last_seen": e.timestamp}
        b = buckets[key]
        b["count"] += 1
        b["first_seen"] = min(b["first_seen"], e.timestamp)
        b["last_seen"] = max(b["last_seen"], e.timestamp)

    with transaction.atomic():
        for (t_id, b_start, b_sz, src, evt_type), vals in buckets.items():
            Aggregate.objects.update_or_create(
                tenant_id=t_id,
                bucket_start=b_start,
                bucket_size=b_sz,
                source=src,
                event_type=evt_type,
                defaults={
                    "count": vals["count"],
                    "first_seen": vals["first_seen"],
                    "last_seen": vals["last_seen"],
                },
            )

    return len(buckets)


def query_metrics(
    tenant_id: str,
    bucket_size: str = "hour",
    source: Optional[str] = None,
    event_type: Optional[str] = None,
    from_dt: Optional[datetime] = None,
    to_dt: Optional[datetime] = None,
):
    qs = Aggregate.objects.filter(tenant_id=tenant_id, bucket_size=bucket_size)
    if source:
        qs = qs.filter(source=source)
    if event_type:
        qs = qs.filter(event_type=event_type)
    if from_dt:
        qs = qs.filter(bucket_start__gte=from_dt)
    if to_dt:
        qs = qs.filter(bucket_start__lte=to_dt)
    return qs.order_by("bucket_start")
