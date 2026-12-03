"""Integer-only geometry for owner-scoped report series, not a financial calculator."""

from datetime import timedelta

import jdatetime
from django.utils import timezone

from apps.core.formatting import jalali, toman
from apps.finance.views import MONTHS

PERSIAN_DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")
TOP = 20
BASE = 244
HEIGHT = BASE - TOP


def _axis_step(maximum: int) -> int:
    """Use a common zero-based scale, rounded up to 1/2/5 × 10^n."""
    target = max(1, (maximum + 3) // 4)
    power = 10 ** (len(str(target)) - 1)
    return next(power * factor for factor in (1, 2, 5, 10) if power * factor >= target)


def _series(rows, year, month, today):
    current = jdatetime.date.fromgregorian(date=today)
    if month is None:
        lookup = {row["label"]: row for row in rows}
        return [
            (label, label, lookup.get(label, {}), (year, i) > (current.year, current.month))
            for i, label in enumerate(MONTHS, 1)
        ]
    start = jdatetime.date(year, month, 1).togregorian()
    end = (
        jdatetime.date(year, month + 1, 1) if month < 12 else jdatetime.date(year + 1, 1, 1)
    ).togregorian()
    lookup = {row["date"]: row for row in rows}
    return [
        (jalali(day), str(offset + 1).translate(PERSIAN_DIGITS), lookup.get(day, {}), day > today)
        for offset in range((end - start).days)
        for day in (start + timedelta(days=offset),)
    ]


def chart_geometry(rows, year: int, month: int | None = None, *, today=None) -> dict:
    """Keep exact values for labels; only round the SVG coordinates to pixels."""
    series = _series(rows, year, month, today or timezone.localdate())
    maximum = max(
        (max(row.get("income", 0), row.get("expense", 0)) for _, _, row, _ in series), default=0
    )
    step = _axis_step(maximum)
    ceiling = step * 4
    slot = 36 if month is not None else 74
    plot = len(series) * slot
    axis = 16 + plot
    width = axis + max(110, len(f"{ceiling:,}") * 8 + 30)
    bar = 10 if month is not None else 21
    points = []
    for i, (label, short, row, future) in enumerate(series):
        income, expense = row.get("income", 0), row.get("expense", 0)
        balance = income - expense
        center = axis - i * slot - slot // 2
        income_h = max(1, income * HEIGHT // ceiling) if income else 0
        expense_h = max(1, expense * HEIGHT // ceiling) if expense else 0
        points.append(
            {
                "label": label,
                "short": short,
                "future": future,
                "income": income,
                "expense": expense,
                "balance": balance,
                "count": row.get("count", 0),
                "x": center,
                "income_x": center + 2,
                "expense_x": center - bar - 2,
                "income_y": BASE - income_h,
                "expense_y": BASE - expense_h,
                "income_h": income_h,
                "expense_h": expense_h,
                "description": f"{label}؛ درآمد {toman(income)}؛ هزینه {toman(expense)}؛ مانده {toman(balance)}"
                if not future
                else f"{label}؛ هنوز نرسیده",
            }
        )
    return {
        "points": points,
        "width": width,
        "axis": axis,
        "bar": bar,
        "base": BASE,
        "ticks": [
            {
                "y": BASE - i * HEIGHT // 4,
                "label": f"{step * i:,}".translate(PERSIAN_DIGITS).replace(",", "٬"),
            }
            for i in range(5)
        ],
        "has_data": bool(maximum),
        "daily": month is not None,
        "totals": {
            key: sum(point[key] for point in points) for key in ("income", "expense", "balance")
        },
    }
