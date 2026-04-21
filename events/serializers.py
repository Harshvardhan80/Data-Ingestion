import json
from datetime import timezone
from rest_framework import serializers
from django.conf import settings
from .models import Event, Aggregate


class EventSerializer(serializers.ModelSerializer):
    # Override event_id to remove DRF's auto-added UniqueValidator.
    # Idempotency (get_or_create) is handled in the service layer.
    event_id = serializers.CharField(max_length=255, validators=[])

    class Meta:
        model = Event
        fields = ["event_id", "tenant_id", "source", "event_type", "timestamp", "payload", "created_at"]
        read_only_fields = ["created_at"]
        validators = []

    def validate_timestamp(self, value):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    def validate_payload(self, value):
        if len(json.dumps(value)) > settings.MAX_PAYLOAD_BYTES_PER_EVENT:
            raise serializers.ValidationError("payload too large (max 64KB per event)")
        return value

    def validate_event_id(self, value):
        if not value or len(value) > 255:
            raise serializers.ValidationError("event_id must be 1-255 chars")
        return value


class BulkEventSerializer(serializers.Serializer):
    events = serializers.ListField(
        child=EventSerializer(),
        min_length=1,
    )

    def validate_events(self, value):
        if len(value) > settings.MAX_BULK_EVENTS:
            raise serializers.ValidationError(
                f"Too many events. Max is {settings.MAX_BULK_EVENTS}."
            )
        return value


class AggregateSerializer(serializers.ModelSerializer):
    class Meta:
        model = Aggregate
        fields = ["tenant_id", "bucket_start", "bucket_size", "source", "event_type",
                  "count", "first_seen", "last_seen"]


class BulkResponseSerializer(serializers.Serializer):
    accepted = serializers.IntegerField()
    duplicates = serializers.IntegerField()
    errors = serializers.IntegerField()
