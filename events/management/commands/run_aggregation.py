"""
Management command: run_aggregation
Usage:
    python manage.py run_aggregation --tenant-id acme --bucket-size hour
    python manage.py run_aggregation --tenant-id acme --bucket-size minute --from 2024-01-01 --to 2024-02-01
"""
from datetime import datetime
from django.core.management.base import BaseCommand
from events.aggregation import run_aggregation


class Command(BaseCommand):
    help = "Run incremental event aggregation for a tenant"

    def add_arguments(self, parser):
        parser.add_argument("--tenant-id", required=True)
        parser.add_argument("--bucket-size", default="hour", choices=["minute", "hour"])
        parser.add_argument("--from", dest="from_dt", default=None)
        parser.add_argument("--to", dest="to_dt", default=None)

    def handle(self, *args, **options):
        from_dt = datetime.fromisoformat(options["from_dt"]) if options["from_dt"] else None
        to_dt = datetime.fromisoformat(options["to_dt"]) if options["to_dt"] else None

        buckets = run_aggregation(
            tenant_id=options["tenant_id"],
            bucket_size=options["bucket_size"],
            from_dt=from_dt,
            to_dt=to_dt,
        )
        self.stdout.write(
            self.style.SUCCESS(
                f"Aggregated {buckets} buckets for tenant={options['tenant_id']}, "
                f"bucket_size={options['bucket_size']}"
            )
        )
