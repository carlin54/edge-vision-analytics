from datetime import datetime

from django.core.management.base import BaseCommand
from django.utils import timezone

from events.demo_data import generate
from events.ingest import event_from_payload
from events.models import Event


class Command(BaseCommand):
    help = "Insert deterministic synthetic rabbit/car/cat/dog events so the dashboard has data."

    def add_arguments(self, parser):
        parser.add_argument("--hours", type=float, default=24)
        parser.add_argument("--seed", type=int, default=7)
        parser.add_argument("--end", help="ISO datetime the data ends at (default: now)")
        parser.add_argument("--clear", action="store_true", help="Delete all events first")

    def handle(self, *args, **opts):
        end = datetime.fromisoformat(opts["end"]) if opts["end"] else timezone.now()
        if timezone.is_naive(end):
            end = timezone.make_aware(end)
        if opts["clear"]:
            Event.objects.all().delete()
        n = seed(end, opts["hours"], opts["seed"])
        self.stdout.write(self.style.SUCCESS(f"Inserted {n} demo events ending {end.isoformat()}"))


def seed(end, hours=24, seed_value=7) -> int:
    events = [event_from_payload(p) for p in generate(end, hours, seed_value)]
    Event.objects.bulk_create(events, batch_size=2000)
    return len(events)
