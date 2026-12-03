"""Present recorded login metadata without displaying untrusted raw user agents."""

from django import template

register = template.Library()


@register.filter
def browser_label(row):
    if row.browser:
        return row.browser
    agent = (row.user_agent or "")[:2048].lower()
    for tokens, label in (
        (("edg/", "edga/", "edgios/"), "Microsoft Edge"),
        (("opr/", "opera/"), "Opera"),
        (("firefox/", "fxios/"), "Firefox"),
        (("samsungbrowser/",), "Samsung Internet"),
        (("chrome/", "crios/"), "Chrome"),
        (("safari/",), "Safari"),
    ):
        if any(token in agent for token in tokens):
            return f"{label} (تقریبی)"
    return "ثبت نشده"
