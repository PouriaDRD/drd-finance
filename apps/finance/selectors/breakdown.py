"""Presentation of exact category totals by direction, without extra queries."""

from apps.core.formatting import PERSIAN


def category_sections(rows, summary):
    """Keep exact amounts/counts and integer-scaled shares of each direction."""
    sections = []
    for kind, label in (("income", "درآمدها"), ("expense", "هزینه‌ها")):
        total = summary[kind]
        items = []
        for row in rows:
            if row["type"] != kind:
                continue
            amount = row[kind]
            # Round to one decimal percentage point, then clamp the decorative bar.
            share = (amount * 1000 + total // 2) // total if total else 0
            whole, fraction = divmod(share, 10)
            items.append(
                {
                    "name": row["category__name"] or "فاقد دسته‌بندی",
                    "amount": amount,
                    "count": row["count"],
                    "share_units": min(1000, share),
                    "share_label": f"{whole}.{fraction}".replace(".", "٫").translate(PERSIAN) + "٪",
                }
            )
        items.sort(key=lambda item: (-item["amount"], item["name"]))
        sections.append(
            {
                "kind": kind,
                "label": label,
                "total": total,
                "count": sum(item["count"] for item in items),
                "items": items,
            }
        )
    return sections
