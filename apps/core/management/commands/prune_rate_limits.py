"""Remove obsolete rate-limit counters during scheduled maintenance."""

import time

from django.core.management.base import BaseCommand

from apps.core.models import RateBucket


class Command(BaseCommand):
    help = "Remove rate-limit counters older than 24 hours."

    def handle(self, *args, **options):
        deleted, _ = RateBucket.objects.filter(window__lt=int(time.time()) - 86400).delete()
        self.stdout.write(self.style.SUCCESS(f"Removed {deleted} expired counters."))
