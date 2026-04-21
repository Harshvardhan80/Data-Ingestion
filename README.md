# Data Ingestion & Aggregation Service (Django)

## Quick Start

```bash
# 1. Install dependencies
pip install -r requirements.txt

# 2. Run migrations (SQLite by default)
python manage.py migrate

# 3. Start the server
python manage.py runserver 8000

# 4. Run tests
pytest

# 5. Run background aggregation worker (CLI)
python manage.py run_aggregation --tenant-id acme --bucket-size hour
```

## API Endpoints

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/events` | Ingest single event (idempotent on `event_id`) |
| `POST` | `/events/bulk` | Ingest up to 5,000 events |
| `GET` | `/events` | List events (`tenant_id` required) |
| `GET` | `/metrics` | Pre-computed aggregated counts |
| `GET` | `/health` | Liveness check |
| `GET` | `/ready` | Readiness + DB connectivity check |

### Example requests

```bash
# Single event
curl -X POST http://localhost:8000/events \
  -H "Content-Type: application/json" \
  -d '{"event_id":"e1","tenant_id":"acme","source":"web","event_type":"click","timestamp":"2024-06-01T10:00:00Z","payload":{}}'

# Bulk events
curl -X POST http://localhost:8000/events/bulk \
  -H "Content-Type: application/json" \
  -d '{"events":[{"event_id":"e2","tenant_id":"acme","source":"mobile","event_type":"view","timestamp":"2024-06-01T10:01:00Z","payload":{}}]}'

# Query events with filters
curl "http://localhost:8000/events?tenant_id=acme&source=web&from=2024-06-01T00:00:00Z&page=1&page_size=50"

# Query metrics (reads pre-computed aggregates table)
curl "http://localhost:8000/metrics?tenant_id=acme&bucket_size=hour&source=web"

# Run aggregation manually
python manage.py run_aggregation --tenant-id acme --bucket-size hour
python manage.py run_aggregation --tenant-id acme --bucket-size minute --from 2024-06-01 --to 2024-06-02
```

---

## Architecture Notes

### Framework Choice: Django + DRF

Django was chosen for its mature ORM, built-in migration system, and Django REST Framework's powerful serialization layer. DRF's `ModelSerializer` handles field validation, type coercion, and output formatting out of the box.

### Idempotency & Concurrency Safety

- Single events use `Event.objects.get_or_create(event_id=..., defaults={...})` — atomic at the DB level.
- Bulk ingestion pre-fetches existing IDs per chunk, then calls `bulk_create(ignore_conflicts=True)` — safe under concurrent load since the unique constraint on `event_id` (primary key) is the final arbiter.
- `event_id` as PK enforces uniqueness at the database constraint level, making race conditions impossible to produce duplicates.

### Bulk Ingestion Performance

- Events are processed in **chunks of 500** to keep memory usage bounded for 5,000-event requests.
- Each chunk is a single `bulk_create` SQL statement (~10 round-trips for 5,000 events vs 5,000 individual inserts).
- Intra-chunk deduplication is done in Python before hitting the DB, reducing unnecessary DB roundtrips.

### Aggregation Design

- Aggregates are stored in a dedicated `aggregates` table.
- `update_or_create` with the 5-field unique key makes every aggregation run fully **idempotent** — re-running never inflates counts.
- `GET /metrics` queries the **pre-computed** `aggregates` table — no inline aggregation of raw events.
- The `run_aggregation` management command can be scheduled via cron or Celery beat for periodic incremental updates.

### Database Indexes

```
events:     INDEX(tenant_id, source, event_type)  — filtered queries
            INDEX(tenant_id, timestamp)            — time-range scans
aggregates: INDEX(tenant_id, bucket_start, bucket_size) — metrics lookups
            UNIQUE(tenant_id, bucket_start, bucket_size, source, event_type)
```

### Security & Abuse Controls

- **Payload size**: each event payload capped at 64KB; validated in `EventSerializer`.
- **Bulk limit**: max 5,000 events per request, enforced in `BulkEventSerializer`.
- **UTC enforcement**: timestamps without timezone are coerced to UTC in the serializer `validate_timestamp` method.
- **Input validation**: DRF serializers enforce field types, max lengths, and required fields at the API boundary before any DB call.
- **Rate limiting**: add Django Ratelimit or a reverse-proxy (nginx / Cloudflare) for per-IP throttling in production. DRF's `DEFAULT_THROTTLE_CLASSES` can also be configured.

### Running at Scale

For production load beyond a single server, the recommended additions are:

1. Switch `DB_ENGINE` to PostgreSQL for better concurrency and `ON CONFLICT DO NOTHING` support.
2. Add Celery + Redis for asynchronous background aggregation triggered after bulk ingestion.
3. Add an API gateway or nginx rate-limiting layer in front of Django.
