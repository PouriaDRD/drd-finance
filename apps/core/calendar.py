"""Server-authoritative month geometry for the shared date picker."""

import json
from datetime import date
from functools import lru_cache

import jdatetime
from django.utils import timezone

MIN_YEAR = 1400


@lru_cache(maxsize=4)
def calendar_payload(today: date) -> dict:
    """Return Saturday-first offsets and exact month lengths from jdatetime."""
    current = jdatetime.date.fromgregorian(date=today)
    years = {}
    for year in range(MIN_YEAR, current.year + 1):
        months = []
        for month in range(1, 13):
            first = jdatetime.date(year, month, 1).togregorian()
            if month < 12:
                count = (jdatetime.date(year, month + 1, 1).togregorian() - first).days
            else:
                count = (jdatetime.date(year + 1, 1, 1).togregorian() - first).days
            months.append([(first.weekday() + 2) % 7, count])
        years[str(year)] = months
    return {"today": [current.year, current.month, current.day], "years": years}


def calendar_config() -> str:
    """Serialize only public calendar geometry, using the active Tehran date."""
    return json.dumps(calendar_payload(timezone.localdate()), separators=(",", ":"))
