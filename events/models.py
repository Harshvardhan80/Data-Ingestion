from django.db import models


class Event(models.Model):
    event_id = models.CharField(max_length=255, primary_key=True)
    tenant_id = models.CharField(max_length=255, db_index=True)
    source = models.CharField(max_length=100)
    event_type = models.CharField(max_length=100)
    timestamp = models.DateTimeField()
    payload = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "events"
        indexes = [
            models.Index(fields=["tenant_id", "source", "event_type"], name="ix_evt_tenant_src_type"),
            models.Index(fields=["tenant_id", "timestamp"], name="ix_evt_tenant_ts"),
        ]
        ordering = ["-timestamp", "event_id"]


class Aggregate(models.Model):
    BUCKET_CHOICES = [("minute", "minute"), ("hour", "hour")]

    tenant_id = models.CharField(max_length=255)
    bucket_start = models.DateTimeField()
    bucket_size = models.CharField(max_length=10, choices=BUCKET_CHOICES)
    source = models.CharField(max_length=100, null=True, blank=True)
    event_type = models.CharField(max_length=100, null=True, blank=True)
    count = models.IntegerField(default=0)
    first_seen = models.DateTimeField()
    last_seen = models.DateTimeField()

    class Meta:
        db_table = "aggregates"
        unique_together = [["tenant_id", "bucket_start", "bucket_size", "source", "event_type"]]
        indexes = [
            models.Index(fields=["tenant_id", "bucket_start", "bucket_size"], name="ix_agg_tenant_bucket"),
        ]
