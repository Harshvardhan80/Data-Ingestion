from datetime import datetime
from django.db import connections
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status

from .serializers import EventSerializer, BulkEventSerializer, AggregateSerializer
from .services import upsert_event, bulk_upsert_events, list_events
from .aggregation import query_metrics


class HealthView(APIView):
    def get(self, request):
        return Response({"status": "ok"})


class ReadyView(APIView):
    def get(self, request):
        try:
            connections["default"].ensure_connection()
            db_status = "up"
        except Exception:
            db_status = "down"
        return Response({
            "status": "ok" if db_status == "up" else "degraded",
            "database": db_status,
        })


class EventView(APIView):
    def post(self, request):
        ser = EventSerializer(data=request.data)
        if not ser.is_valid():
            return Response(ser.errors, status=status.HTTP_422_UNPROCESSABLE_ENTITY)
        event, created = upsert_event(ser.validated_data)
        return Response(EventSerializer(event).data, status=status.HTTP_201_CREATED)

    def get(self, request):
        tenant_id = request.query_params.get("tenant_id")
        if not tenant_id:
            return Response({"detail": "tenant_id is required"}, status=400)

        source = request.query_params.get("source")
        event_type = request.query_params.get("event_type")
        from_dt = _parse_dt(request.query_params.get("from"))
        to_dt = _parse_dt(request.query_params.get("to"))
        try:
            page = max(1, int(request.query_params.get("page", 1)))
            page_size = min(500, max(1, int(request.query_params.get("page_size", 50))))
        except ValueError:
            return Response({"detail": "Invalid pagination params"}, status=400)

        items, total = list_events(tenant_id, source, event_type, from_dt, to_dt, page, page_size)
        return Response({
            "items": EventSerializer(items, many=True).data,
            "total": total,
            "page": page,
            "page_size": page_size,
        })


class BulkEventView(APIView):
    def post(self, request):
        ser = BulkEventSerializer(data=request.data)
        if not ser.is_valid():
            return Response(ser.errors, status=status.HTTP_422_UNPROCESSABLE_ENTITY)
        accepted, duplicates, errors = bulk_upsert_events(ser.validated_data["events"])
        return Response({"accepted": accepted, "duplicates": duplicates, "errors": errors})


class MetricsView(APIView):
    def get(self, request):
        tenant_id = request.query_params.get("tenant_id")
        if not tenant_id:
            return Response({"detail": "tenant_id is required"}, status=400)

        bucket_size = request.query_params.get("bucket_size", "hour")
        if bucket_size not in ("minute", "hour"):
            return Response({"detail": "bucket_size must be 'minute' or 'hour'"}, status=400)

        source = request.query_params.get("source")
        event_type = request.query_params.get("event_type")
        from_dt = _parse_dt(request.query_params.get("from"))
        to_dt = _parse_dt(request.query_params.get("to"))

        qs = query_metrics(tenant_id, bucket_size, source, event_type, from_dt, to_dt)
        return Response(AggregateSerializer(qs, many=True).data)


def _parse_dt(value):
    if not value:
        return None
    try:
        from django.utils.dateparse import parse_datetime
        dt = parse_datetime(value)
        if dt is None:
            dt = datetime.fromisoformat(value)
        return dt
    except Exception:
        return None
