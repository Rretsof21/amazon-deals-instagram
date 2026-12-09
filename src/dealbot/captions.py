"""Template captions. Amazon policy requires a price timestamp, a 'subject to
change' notice and an affiliate disclosure on every post."""
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

DISCLOSURE = "As an Amazon Associate I earn from qualifying purchases."
MAX_TITLE = 90


def short_title(title: str, limit: int = MAX_TITLE) -> str:
    title = " ".join(title.split())
    if len(title) <= limit:
        return title
    cut = title[:limit].rsplit(" ", 1)[0].rstrip(",;:-–")
    return cut + "…"


def price_timestamp(now: datetime, tz: str) -> str:
    local = now.astimezone(ZoneInfo(tz))
    hour = local.strftime("%I:%M %p").lstrip("0")
    return f"{local.strftime('%b')} {local.day}, {local.year} {hour} {local.tzname()}"


def build_manual_caption(deal: dict, hashtags: list[str]) -> str:
    """No price or % off: Amazon only allows those when they come from its API."""
    tags = " ".join(dict.fromkeys(hashtags))
    lines = [
        f"#ad Deal alert: {short_title(deal['title'])}",
        "",
        "Marked down on Amazon right now. Tap the link in our bio to see today's price.",
        "",
        "Deals change fast, so check Amazon for the current price.",
        DISCLOSURE,
        "",
        tags,
    ]
    return "\n".join(lines).strip()[:2200]


def build_caption(deal: dict, now: datetime, tz: str, hashtags: list[str]) -> str:
    was = f" (was {deal['was']})" if deal.get("was") else ""
    tags = " ".join(dict.fromkeys(hashtags))  # de-duplicate, keep order
    lines = [
        f"#ad {deal['percent_off']}% OFF: {short_title(deal['title'])}",
        "",
        f"Now {deal['price']}{was} on Amazon.",
        "Tap the link in our bio to shop this deal.",
        "",
        f"Price accurate as of {price_timestamp(now, tz)} and subject to change.",
        DISCLOSURE,
        "",
        tags,
    ]
    caption = "\n".join(lines).strip()
    return caption[:2200]  # Instagram caption limit
