"""Turns raw Creators API items into ranked, filtered deals."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from .config import Config


def _best_listing(item: dict) -> dict | None:
    listings = (item.get("offersV2") or {}).get("listings") or []
    if not listings:
        return None
    for listing in listings:
        if listing.get("isBuyBoxWinner"):
            return listing
    return listings[0]


def parse_item(item: dict, category: str) -> dict | None:
    """Return a flat deal dict, or None if the item lacks price/savings/image data."""
    listing = _best_listing(item)
    if not listing:
        return None
    price = listing.get("price") or {}
    money = price.get("money") or {}
    savings = price.get("savings") or {}
    basis = (price.get("savingBasis") or {}).get("money") or {}
    image = ((item.get("images") or {}).get("primary") or {}).get("large") or {}
    title = (((item.get("itemInfo") or {}).get("title") or {}).get("displayValue") or "").strip()
    if not (money.get("amount") and savings.get("percentage") and image.get("url") and title):
        return None
    rank = ((item.get("browseNodeInfo") or {}).get("websiteSalesRank") or {}).get("salesRank")
    availability = (listing.get("availability") or {}).get("type")
    return {
        "asin": item["asin"],
        "title": title,
        "url": item.get("detailPageURL"),
        "category": category,
        "price": money.get("displayAmount") or f"${money['amount']:.2f}",
        "price_amount": float(money["amount"]),
        "was": basis.get("displayAmount"),
        "percent_off": int(savings["percentage"]),
        "image_url": image["url"],
        "image_width": image.get("width"),
        "image_height": image.get("height"),
        "sales_rank": rank,
        "availability": availability,
        "merchant": ((listing.get("merchantInfo") or {}).get("name")),
    }


def is_eligible(deal: dict, cfg: Config) -> tuple[bool, str]:
    if deal["percent_off"] < cfg.min_saving_percent:
        return False, "discount below minimum"
    if not deal.get("url") or "tag=" not in deal["url"]:
        return False, "missing affiliate link"
    if deal.get("availability") and deal["availability"] not in ("NOW", "IN_STOCK", "Now"):
        # Unknown availability types are allowed; only explicit out-of-stock style values are rejected.
        if "OUT" in str(deal["availability"]).upper():
            return False, "out of stock"
    w, h = deal.get("image_width"), deal.get("image_height")
    if w and h:
        ratio = w / h
        if not (cfg.min_aspect_ratio <= ratio <= cfg.max_aspect_ratio):
            return False, "image shape not allowed on Instagram"
    if cfg.max_sales_rank and deal.get("sales_rank") and deal["sales_rank"] > cfg.max_sales_rank:
        return False, "not popular enough (sales rank)"
    return True, ""


def recently_posted(history: dict, now: datetime, cooldown_days: int) -> set[str]:
    cutoff = now - timedelta(days=cooldown_days)
    return {asin for asin, ts in history.items() if datetime.fromisoformat(ts) >= cutoff}


def rank_deals(deals: list[dict]) -> list[dict]:
    """Biggest discount first; better (lower) sales rank breaks ties."""
    return sorted(deals, key=lambda d: (-d["percent_off"], d.get("sales_rank") or 10**9))


def find_deals(api, cfg: Config, history: dict, now: datetime | None = None,
               log=print) -> list[dict]:
    now = now or datetime.now(timezone.utc)
    skip = recently_posted(history, now, cfg.repeat_cooldown_days)
    seen: dict[str, dict] = {}
    failures, searches, last_error = 0, 0, None
    for cat in cfg.categories:
        for kw in cat.keywords:
            searches += 1
            try:
                items = api.search_items(kw, cat.search_index, cfg.min_saving_percent, cfg.min_stars)
            except Exception as exc:  # keep going if one keyword fails
                failures += 1
                last_error = exc
                log(f"  ! search '{kw}' in {cat.search_index} failed: {exc}")
                continue
            kept = 0
            for item in items:
                deal = parse_item(item, cat.name)
                if not deal or deal["asin"] in seen or deal["asin"] in skip:
                    continue
                ok, _why = is_eligible(deal, cfg)
                if ok:
                    deal["found_at"] = now.isoformat()
                    seen[deal["asin"]] = deal
                    kept += 1
            log(f"  {cat.name} / {kw}: {len(items)} results, {kept} kept")
    if searches and failures == searches:
        raise RuntimeError(f"Every Amazon search failed; last error: {last_error}")
    return rank_deals(list(seen.values()))


def pick_balanced(deals: list[dict], count: int) -> list[dict]:
    """Take the top deals while alternating categories so one category can't crowd out the other."""
    by_cat: dict[str, list[dict]] = {}
    for d in deals:
        by_cat.setdefault(d["category"], []).append(d)
    picked: list[dict] = []
    while len(picked) < count and any(by_cat.values()):
        for cat in list(by_cat):
            if by_cat[cat] and len(picked) < count:
                picked.append(by_cat[cat].pop(0))
    return picked
