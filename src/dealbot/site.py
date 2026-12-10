"""Builds the link-in-bio page (docs/index.html, served by GitHub Pages)."""
from __future__ import annotations

from datetime import datetime, timedelta
from html import escape
from pathlib import Path

from .captions import DISCLOSURE, price_timestamp, short_title
from .config import ROOT

PAGE_PATH = ROOT / "docs" / "index.html"

TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex">
<title>Today's Amazon Deals</title>
<style>
  :root {{ color-scheme: light dark; --bg:#fafafa; --card:#fff; --ink:#111; --muted:#666; --accent:#e4572e; }}
  @media (prefers-color-scheme: dark) {{ :root {{ --bg:#111; --card:#1c1c1c; --ink:#eee; --muted:#aaa; }} }}
  body {{ margin:0; font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif; background:var(--bg); color:var(--ink); }}
  main {{ max-width:560px; margin:0 auto; padding:20px 16px 40px; }}
  h1 {{ font-size:1.4rem; margin:0 0 4px; }}
  .note {{ color:var(--muted); font-size:.85rem; margin:0 0 16px; line-height:1.4; }}
  .deal {{ display:flex; gap:12px; align-items:center; background:var(--card); border-radius:12px; padding:12px; margin-bottom:12px; box-shadow:0 1px 3px rgba(0,0,0,.08); }}
  .deal img {{ width:88px; height:88px; object-fit:contain; background:#fff; border-radius:8px; flex:none; }}
  .num {{ color:var(--muted); font-size:.8rem; }}
  .title {{ font-size:.95rem; margin:2px 0 6px; line-height:1.3; }}
  .price {{ font-weight:700; }} .was {{ color:var(--muted); text-decoration:line-through; margin-left:6px; }}
  .off {{ color:#1e9e57; font-weight:700; margin-left:6px; }}
  .asof {{ color:var(--muted); font-size:.75rem; margin-top:4px; }}
  a.shop {{ display:inline-block; margin-top:8px; background:var(--accent); color:#fff; text-decoration:none; padding:6px 12px; border-radius:6px; font-size:.85rem; font-weight:600; }}
  .empty {{ text-align:center; color:var(--muted); padding:40px 0; }}
</style>
</head>
<body>
<main>
<h1>Today's Amazon Deals</h1>
<p class="note">{disclosure} Prices and availability are accurate as of the date/time shown and are subject to change. Any price and availability information displayed on Amazon at the time of purchase will apply.</p>
{cards}
</main>
</body>
</html>
"""


def _manual_card(n: int, deal: dict, tz: str = "America/Chicago") -> str:
    pct = ""
    if deal.get("percent_off"):
        asof = price_timestamp(datetime.fromisoformat(deal["posted_at"]), tz)
        pct = (f'<span class="off" style="margin-left:0">{deal["percent_off"]}% off</span>'
               f'<div class="asof">Discount as of {escape(asof)}</div>')
    return f"""<div class="deal">
  <img src="{escape(deal['image_url'])}" alt="{escape(short_title(deal['title'], 110))}" loading="lazy">
  <div>
    <div class="num">Deal #{n} · {escape(deal['category'])}</div>
    <div class="title">{escape(short_title(deal['title'], 110))}</div>
    {pct}
    <a class="shop" href="{escape(deal['url'])}" rel="sponsored nofollow noopener" target="_blank">See today's price on Amazon</a>
  </div>
</div>"""


def _card(n: int, deal: dict, tz: str) -> str:
    if deal.get("source") == "manual":
        return _manual_card(n, deal, tz)
    was = f'<span class="was">{escape(deal["was"])}</span>' if deal.get("was") else ""
    asof = price_timestamp(datetime.fromisoformat(deal["posted_at"]), tz)
    return f"""<div class="deal">
  <img src="{escape(deal['image_url'])}" alt="{escape(short_title(deal['title'], 110))}" loading="lazy">
  <div>
    <div class="num">Deal #{n} · {escape(deal['category'])}</div>
    <div class="title">{escape(short_title(deal['title'], 110))}</div>
    <span class="price">{escape(deal['price'])}</span>{was}<span class="off">{deal['percent_off']}% off</span>
    <div class="asof">Price as of {escape(asof)}</div>
    <a class="shop" href="{escape(deal['url'])}" rel="sponsored nofollow noopener" target="_blank">Shop on Amazon</a>
  </div>
</div>"""


def build_site(state: dict, now: datetime, tz: str, path: Path = PAGE_PATH) -> int:
    """API deals stay 24 hours (Amazon allows price data to be cached that long).
    Manual deals carry no price, so they stay 3 days."""
    def live_for(p: dict) -> bool:
        hours = 72 if p.get("source") == "manual" else 24
        return datetime.fromisoformat(p["posted_at"]) >= now - timedelta(hours=hours)
    live = [p for p in state.get("posted", []) if live_for(p)]
    live.sort(key=lambda p: p["posted_at"], reverse=True)
    cards = "\n".join(_card(d.get("deal_no") or len(live) - i, d, tz) for i, d in enumerate(live)) or \
        '<p class="empty">New deals are posted every day. Check back soon!</p>'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(TEMPLATE.format(disclosure=escape(DISCLOSURE), cards=cards))
    return len(live)
