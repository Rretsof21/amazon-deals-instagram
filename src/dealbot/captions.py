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


def build_manual_caption(deal: dict, hashtags: list[str], now: datetime | None = None,
                         tz: str = "America/Chicago") -> str:
    """No dollar prices: Amazon only allows those when they come from its API.
    A % off you entered is shown with a timestamp, since promotions end."""
    tags = " ".join(dict.fromkeys(hashtags))
    pct = deal.get("percent_off")
    head = f"#ad {pct}% OFF: " if pct else "#ad Deal alert: "
    when = f" as of {price_timestamp(now, tz)}" if (pct and now) else ""
    body = (f"{pct}% off on Amazon{when}. Tap the link in our bio to see today's price."
            if pct else "Marked down on Amazon right now. Tap the link in our bio to see today's price.")
    lines = [
        f"{head}{short_title(deal['title'], 150)}",
        "",
        body,
        "",
        "Discounts can end at any time, so check Amazon for the current price.",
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
