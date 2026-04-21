import json
import pytest
from datetime import datetime, timezone
from django.test import TestCase, Client
from django.urls import reverse

BASE_EVENT = {
    "event_id": "evt-001",
    "tenant_id": "tenant-a",
    "source": "web",
    "event_type": "click",
    "timestamp": "2024-06-01T10:00:00Z",
    "payload": {"key": "val"},
}


def post_json(client, url, data):
    return client.post(url, json.dumps(data), content_type="application/json")


def get_json(client, url, params=None):
    if params:
        qs = "&".join(f"{k}={v}" for k, v in params.items())
        url = f"{url}?{qs}"
    return client.get(url)


# ── Health ─────────────────────────────────────────────────────────────────────

@pytest.mark.django_db
def test_health(client):
    r = get_json(client, "/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


@pytest.mark.django_db
def test_ready(client):
    r = get_json(client, "/ready")
    assert r.status_code == 200
    assert r.json()["database"] == "up"


# ── Idempotency ────────────────────────────────────────────────────────────────

@pytest.mark.django_db
def test_single_event_created(client):
    r = post_json(client, "/events", BASE_EVENT)
    assert r.status_code == 201
    assert r.json()["event_id"] == "evt-001"


@pytest.mark.django_db
def test_duplicate_event_idempotent(client):
    r1 = post_json(client, "/events", BASE_EVENT)
    r2 = post_json(client, "/events", BASE_EVENT)
    assert r1.status_code == 201
    assert r2.status_code == 201
    r = get_json(client, "/events", {"tenant_id": "tenant-a"})
    assert r.json()["total"] == 1


@pytest.mark.django_db
def test_idempotent_returns_same_data(client):
    post_json(client, "/events", BASE_EVENT)
    post_json(client, "/events", BASE_EVENT)
    r = get_json(client, "/events", {"tenant_id": "tenant-a"})
    items = r.json()["items"]
    assert len(items) == 1
    assert items[0]["event_id"] == "evt-001"


# ── Bulk Ingestion ─────────────────────────────────────────────────────────────

@pytest.mark.django_db
def test_bulk_ingestion(client):
    events = [{**BASE_EVENT, "event_id": f"evt-{i}"} for i in range(100)]
    r = post_json(client, "/events/bulk", {"events": events})
    assert r.status_code == 200
    data = r.json()
    assert data["accepted"] == 100
    assert data["duplicates"] == 0
    assert data["errors"] == 0


@pytest.mark.django_db
def test_bulk_deduplication(client):
    events = [{**BASE_EVENT, "event_id": f"evt-{i % 10}"} for i in range(100)]
    r = post_json(client, "/events/bulk", {"events": events})
    data = r.json()
    assert data["accepted"] == 10
    assert data["duplicates"] == 90


@pytest.mark.django_db
def test_bulk_exceeds_limit(client):
    events = [{**BASE_EVENT, "event_id": f"evt-{i}"} for i in range(5001)]
    r = post_json(client, "/events/bulk", {"events": events})
    assert r.status_code == 422


@pytest.mark.django_db
def test_bulk_invalid_payload_rejected(client):
    bad_event = {**BASE_EVENT, "event_id": "bad-1", "payload": {"x": "a" * 70000}}
    r = post_json(client, "/events/bulk", {"events": [bad_event]})
    assert r.status_code == 422


@pytest.mark.django_db
def test_bulk_missing_field_rejected(client):
    bad_event = {"event_id": "bad-2", "tenant_id": "tenant-a"}  # missing required fields
    r = post_json(client, "/events/bulk", {"events": [bad_event]})
    assert r.status_code == 422


# ── GET /events ────────────────────────────────────────────────────────────────

@pytest.mark.django_db
def test_get_events_requires_tenant(client):
    r = get_json(client, "/events")
    assert r.status_code == 400


@pytest.mark.django_db
def test_get_events_pagination(client):
    events = [{**BASE_EVENT, "event_id": f"pg-{i}", "timestamp": f"2024-06-{(i%28)+1:02d}T10:00:00Z"}
              for i in range(20)]
    post_json(client, "/events/bulk", {"events": events})

    r = get_json(client, "/events", {"tenant_id": "tenant-a", "page": "1", "page_size": "5"})
    data = r.json()
    assert len(data["items"]) == 5
    assert data["total"] == 20
    assert data["page"] == 1


@pytest.mark.django_db
def test_get_events_filter_source(client):
    e1 = {**BASE_EVENT, "event_id": "src-web", "source": "web"}
    e2 = {**BASE_EVENT, "event_id": "src-mobile", "source": "mobile"}
    post_json(client, "/events", e1)
    post_json(client, "/events", e2)

    r = get_json(client, "/events", {"tenant_id": "tenant-a", "source": "mobile"})
    items = r.json()["items"]
    assert len(items) == 1
    assert items[0]["source"] == "mobile"


@pytest.mark.django_db
def test_get_events_filter_event_type(client):
    e1 = {**BASE_EVENT, "event_id": "type-click", "event_type": "click"}
    e2 = {**BASE_EVENT, "event_id": "type-view", "event_type": "view"}
    post_json(client, "/events", e1)
    post_json(client, "/events", e2)

    r = get_json(client, "/events", {"tenant_id": "tenant-a", "event_type": "view"})
    items = r.json()["items"]
    assert all(i["event_type"] == "view" for i in items)


@pytest.mark.django_db
def test_get_events_time_filter(client):
    events = [
        {**BASE_EVENT, "event_id": "tf-1", "timestamp": "2024-06-01T08:00:00Z"},
        {**BASE_EVENT, "event_id": "tf-2", "timestamp": "2024-06-01T12:00:00Z"},
        {**BASE_EVENT, "event_id": "tf-3", "timestamp": "2024-06-01T18:00:00Z"},
    ]
    post_json(client, "/events/bulk", {"events": events})

    r = get_json(client, "/events", {
        "tenant_id": "tenant-a",
        "from": "2024-06-01T10:00:00Z",
        "to": "2024-06-01T14:00:00Z",
    })
    items = r.json()["items"]
    assert len(items) == 1
    assert items[0]["event_id"] == "tf-2"


@pytest.mark.django_db
def test_get_events_tenant_isolation(client):
    e1 = {**BASE_EVENT, "event_id": "iso-a", "tenant_id": "tenant-a"}
    e2 = {**BASE_EVENT, "event_id": "iso-b", "tenant_id": "tenant-b"}
    post_json(client, "/events", e1)
    post_json(client, "/events", e2)

    r = get_json(client, "/events", {"tenant_id": "tenant-a"})
    assert r.json()["total"] == 1
    assert r.json()["items"][0]["event_id"] == "iso-a"


# ── Aggregation ────────────────────────────────────────────────────────────────

@pytest.mark.django_db
def test_aggregation_correctness(client):
    events = [{**BASE_EVENT, "event_id": f"agg-{i}", "timestamp": "2024-06-01T10:05:00Z"}
              for i in range(5)]
    post_json(client, "/events/bulk", {"events": events})

    from events.aggregation import run_aggregation
    run_aggregation("tenant-a", "hour")

    r = get_json(client, "/metrics", {"tenant_id": "tenant-a", "bucket_size": "hour"})
    data = r.json()
    assert len(data) > 0
    assert data[0]["count"] == 5


@pytest.mark.django_db
def test_aggregation_idempotent(client):
    events = [{**BASE_EVENT, "event_id": f"idem-{i}", "timestamp": "2024-06-01T11:00:00Z"}
              for i in range(3)]
    post_json(client, "/events/bulk", {"events": events})

    from events.aggregation import run_aggregation
    run_aggregation("tenant-a", "hour")
    run_aggregation("tenant-a", "hour")  # run twice

    r = get_json(client, "/metrics", {"tenant_id": "tenant-a", "bucket_size": "hour"})
    total = sum(b["count"] for b in r.json())
    assert total == 3  # not 6


@pytest.mark.django_db
def test_aggregation_minute_bucket(client):
    events = [
        {**BASE_EVENT, "event_id": "min-1", "timestamp": "2024-06-01T10:01:30Z"},
        {**BASE_EVENT, "event_id": "min-2", "timestamp": "2024-06-01T10:01:45Z"},
        {**BASE_EVENT, "event_id": "min-3", "timestamp": "2024-06-01T10:02:10Z"},
    ]
    post_json(client, "/events/bulk", {"events": events})

    from events.aggregation import run_aggregation
    run_aggregation("tenant-a", "minute")

    r = get_json(client, "/metrics", {"tenant_id": "tenant-a", "bucket_size": "minute"})
    buckets = r.json()
    assert len(buckets) == 2  # 10:01 and 10:02 buckets


@pytest.mark.django_db
def test_metrics_requires_tenant(client):
    r = get_json(client, "/metrics")
    assert r.status_code == 400


@pytest.mark.django_db
def test_metrics_invalid_bucket_size(client):
    r = get_json(client, "/metrics", {"tenant_id": "tenant-a", "bucket_size": "day"})
    assert r.status_code == 400


# ── Time window edge cases ─────────────────────────────────────────────────────

@pytest.mark.django_db
def test_time_window_boundary(client):
    events = [
        {**BASE_EVENT, "event_id": "tw-1", "timestamp": "2024-06-01T09:59:00Z"},
        {**BASE_EVENT, "event_id": "tw-2", "timestamp": "2024-06-01T10:00:00Z"},
        {**BASE_EVENT, "event_id": "tw-3", "timestamp": "2024-06-01T10:59:00Z"},
        {**BASE_EVENT, "event_id": "tw-4", "timestamp": "2024-06-01T11:00:00Z"},
    ]
    post_json(client, "/events/bulk", {"events": events})

    from events.aggregation import run_aggregation
    run_aggregation("tenant-a", "hour")

    r = get_json(client, "/metrics", {
        "tenant_id": "tenant-a",
        "bucket_size": "hour",
        "from": "2024-06-01T10:00:00Z",
        "to": "2024-06-01T10:59:59Z",
    })
    buckets = r.json()
    # Should only return the 10:00 UTC bucket (not 09:00 or 11:00)
    assert len(buckets) == 1
    from datetime import datetime, timezone
    bucket_dt = datetime.fromisoformat(buckets[0]["bucket_start"])
    bucket_utc = bucket_dt.astimezone(timezone.utc)
    assert bucket_utc.hour == 10 and bucket_utc.minute == 0


# ── Concurrency safety ─────────────────────────────────────────────────────────

@pytest.mark.django_db(transaction=True)
def test_concurrent_duplicate_ingestion():
    """Concurrent inserts of same event_id should not duplicate."""
    import threading
    from events.services import upsert_event
    from events.serializers import EventSerializer

    ser = EventSerializer(data=BASE_EVENT)
    ser.is_valid()

    results = []

    def insert():
        try:
            _, created = upsert_event(ser.validated_data)
            results.append(created)
        except Exception:
            results.append(False)

    threads = [threading.Thread(target=insert) for _ in range(10)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    from events.models import Event
    count = Event.objects.filter(event_id="evt-001").count()
    assert count == 1
    assert sum(results) == 1  # exactly one created=True


# ── UTC enforcement ────────────────────────────────────────────────────────────

@pytest.mark.django_db
def test_naive_timestamp_coerced_to_utc(client):
    event = {**BASE_EVENT, "event_id": "utc-1", "timestamp": "2024-06-01T10:00:00"}  # no Z
    r = post_json(client, "/events", event)
    assert r.status_code == 201
    # Stored timestamp should have timezone info
    from events.models import Event
    e = Event.objects.get(event_id="utc-1")
    assert e.timestamp.tzinfo is not None
