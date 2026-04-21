from django.urls import path
from .views import EventView, BulkEventView, MetricsView, HealthView, ReadyView

urlpatterns = [
    path("health", HealthView.as_view()),
    path("ready", ReadyView.as_view()),
    path("events", EventView.as_view()),
    path("events/bulk", BulkEventView.as_view()),
    path("metrics", MetricsView.as_view()),
]
