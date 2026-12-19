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


MAX_HASHTAGS = 5  # Instagram's limit per post


def _tags(hashtags: list[str]) -> str:
    return " ".join(list(dict.fromkeys(hashtags))[:MAX_HASHTAGS])


def _keyword(deal: dict) -> str:
    """What the item is, in plain search words ("wireless over-ear headphones")."""
    from .illustrate import ALIASES, product_type
    title = " ".join(deal.get("title", "").split())
    if len(title) <= 60:  # a short name you typed reads best as is
        return title
    kind = product_type(title)
    if kind and kind not in ALIASES.values():
        return kind[:1].upper() + kind[1:]
    return short_title(title, 60)


def _deal_line(deal: dict) -> str:
    return f"Link in bio, deal #{deal['deal_no']}" if deal.get("deal_no") else "Link in bio"


def _engage(brand: dict | None, deal_no: int | None = None, closing: str | None = None) -> list[str]:
    """Rotating closing line (send / save / question, so captions don't repeat) + the comment keyword."""
    from .hooks import closer
    brand = brand or {}
    out = []
    line = closing or (closer(deal_no) if deal_no else brand.get("caption_question"))
    if line:
        out.append(line)
    if brand.get("comment_keyword"):
        out.append(f"Comment {brand['comment_keyword']} and I'll send you the link.")
    return [" ".join(out)] if out else []


def build_manual_caption(deal: dict, hashtags: list[str], now: datetime | None = None,
                         tz: str = "America/Chicago", brand: dict | None = None) -> str:
    """Short caption: keyword line, #ad + deal number, % with timestamp, disclosure, up to 5 tags.
    No dollar prices: Amazon only allows those when they come from its API."""
    pct = deal.get("percent_off")
    head = f"{pct}% off: {_keyword(deal)}" if pct else f"Tech find: {_keyword(deal)}"
    lines = [f"#ad {deal['hook']}", head] if deal.get("hook") else [f"#ad {head}"]
    lines.append(_deal_line(deal))
    if pct and now:
        lines.append(f"{pct}% off as of {price_timestamp(now, tz)}. Deals can end anytime.")
    else:
        lines.append("Check Amazon for today's price.")
    lines += _engage(brand, deal.get("deal_no")) + [DISCLOSURE, "", _tags(hashtags)]
    return "\n".join(lines).strip()[:2200]


def build_caption(deal: dict, now: datetime, tz: str, hashtags: list[str], brand: dict | None = None) -> str:
    was = f" (was {deal['was']})" if deal.get("was") else ""
    lines = [
        f"#ad {deal['percent_off']}% off: {_keyword(deal)}",
        _deal_line(deal),
        f"Now {deal['price']}{was}. Price as of {price_timestamp(now, tz)}, subject to change.",
        *_engage(brand),
        DISCLOSURE,
        "",
        _tags(hashtags),
    ]
    return "\n".join(lines).strip()[:2200]  # Instagram caption limit


def build_carousel_caption(title: str, deals: list[dict], hashtags: list[str], now: datetime,
                           tz: str = "America/Chicago", brand: dict | None = None) -> str:
    nums = ", ".join(f"#{d['deal_no']}" for d in deals if d.get("deal_no"))
    lines = [f"#ad {title}" if title.endswith((".", "?", "!")) else f"#ad {title}: {len(deals)} finds", f"Links in bio, deals {nums}" if nums else "Links in bio", ""]
    for i, d in enumerate(deals, 1):
        pct = f" ({d['percent_off']}% off)" if d.get("percent_off") else ""
        no = f"#{d['deal_no']} " if d.get("deal_no") else ""
        lines.append(f"{i}. {no}{_keyword(d)}{pct}")
    if any(d.get("percent_off") for d in deals):
        lines.append(f"Discounts as of {price_timestamp(now, tz)}. Deals can end anytime.")
    lines += [""] + _engage(brand, closing="Save this for gift shopping.") + [DISCLOSURE, "", _tags(hashtags)]
    return "\n".join(lines).strip()[:2200]
