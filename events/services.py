from datetime import datetime, timezone
from typing import Tuple

from django.db import transaction, IntegrityError
from django.db.models import Q

from .models import Event


def upsert_event(data: dict) -> Tuple[Event, bool]:
    """
    Idempotent single-event insert.
    Returns (event, created). Uses get_or_create to handle duplicates safely.
    """
    ts = data["timestamp"]
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    else:
        ts = ts.astimezone(timezone.utc)

    event, created = Event.objects.get_or_create(
        event_id=data["event_id"],
        defaults={
            "tenant_id": data["tenant_id"],
            "source": data["source"],
            "event_type": data["event_type"],
            "timestamp": ts,
            "payload": data.get("payload", {}),
        },
    )
    return event, created


def bulk_upsert_events(events_data: list) -> Tuple[int, int, int]:
    """
    Bulk idempotent insert. Returns (accepted, duplicates, errors).
    Checks existing IDs first per chunk to correctly track duplicates.
    """
    accepted = duplicates = errors = 0
    chunk_size = 500

    for i in range(0, len(events_data), chunk_size):
        chunk = events_data[i : i + chunk_size]
        objs = []
        for d in chunk:
            try:
                ts = d["timestamp"]
                if ts.tzinfo is None:
                    ts = ts.replace(tzinfo=timezone.utc)
                else:
                    ts = ts.astimezone(timezone.utc)
                objs.append(Event(
                    event_id=d["event_id"],
                    tenant_id=d["tenant_id"],
                    source=d["source"],
                    event_type=d["event_type"],
                    timestamp=ts,
                    payload=d.get("payload", {}),
                ))
            except Exception:
                errors += 1

        if not objs:
            continue

        # Deduplicate within the chunk itself (same id may appear multiple times)
        seen_in_chunk = {}
        for o in objs:
            if o.event_id not in seen_in_chunk:
                seen_in_chunk[o.event_id] = o
        intra_dups = len(objs) - len(seen_in_chunk)
        duplicates += intra_dups
        unique_objs = list(seen_in_chunk.values())

        # Check against DB
        existing_ids = set(
            Event.objects.filter(event_id__in=[o.event_id for o in unique_objs])
            .values_list("event_id", flat=True)
        )
        new_objs = [o for o in unique_objs if o.event_id not in existing_ids]
        duplicates += len(unique_objs) - len(new_objs)

        if new_objs:
            created = Event.objects.bulk_create(new_objs, ignore_conflicts=True)
            accepted += len(created)

    return accepted, duplicates, errors


def list_events(tenant_id, source=None, event_type=None, from_dt=None, to_dt=None, page=1, page_size=50):
    qs = Event.objects.filter(tenant_id=tenant_id)
    if source:
        qs = qs.filter(source=source)
    if event_type:
        qs = qs.filter(event_type=event_type)
    if from_dt:
        qs = qs.filter(timestamp__gte=from_dt)
    if to_dt:
        qs = qs.filter(timestamp__lte=to_dt)

    total = qs.count()
    offset = (page - 1) * page_size
    items = list(qs[offset : offset + page_size])
    return items, total
