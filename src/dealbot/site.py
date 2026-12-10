"""Builds the link-in-bio page (docs/index.html, served by GitHub Pages).

Phone-first: brand header, "jump to deal #" box, category chips, full-width images and buttons.
Deals stay 14 days so taps from older posts still land on the product; anything older than
3 days is marked "may have ended". Amazon API prices and images are only shown for 24 hours
(Amazon's caching limit); after that the deal shows without them.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from html import escape
from pathlib import Path

from .captions import DISCLOSURE, price_timestamp, short_title
from .config import ROOT

PAGE_PATH = ROOT / "docs" / "index.html"
KEEP_DAYS = 14
STALE_DAYS = 3
API_PRICE_HOURS = 24

TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{brand}: unique tech finds on Amazon, 30%+ off</title>
<meta name="description" content="{description}">
<link rel="canonical" href="{url}">
<meta property="og:type" content="website">
<meta property="og:title" content="{brand}: unique tech finds on Amazon">
<meta property="og:description" content="{description}">
<meta property="og:url" content="{url}">
{og_image}
<meta name="twitter:card" content="summary_large_image">
<script type="application/ld+json">{jsonld}</script>
<style>
  :root {{ color-scheme: light dark; --bg:#f6f7fb; --card:#fff; --ink:#111; --muted:#667; --accent:#ff5a5f; --teal:#11998e; --chip:#e9ecf5; }}
  @media (prefers-color-scheme: dark) {{ :root {{ --bg:#0f1115; --card:#1a1d24; --ink:#eee; --muted:#a3a8b5; --chip:#262a33; }} }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif; background:var(--bg); color:var(--ink); }}
  main {{ max-width:520px; margin:0 auto; padding:0 14px 40px; }}
  header {{ text-align:center; padding:28px 8px 14px; }}
  .logo {{ width:72px; height:72px; border-radius:50%; margin:0 auto 10px; display:flex; align-items:center; justify-content:center;
           background:linear-gradient(135deg,var(--teal),#38ef7d); color:#fff; font-weight:800; font-size:34px; }}
  h1 {{ font-size:1.5rem; margin:0; }}
  .handle {{ color:var(--muted); margin:2px 0 8px; }}
  .tagline {{ margin:0 0 12px; line-height:1.4; }}
  .follow {{ display:inline-block; background:var(--ink); color:var(--bg); text-decoration:none; font-weight:700; padding:10px 22px; border-radius:999px; }}
  .tools {{ position:sticky; top:0; background:var(--bg); padding:10px 0; z-index:2; }}
  .jump {{ display:flex; gap:8px; }}
  .jump input {{ flex:1; font-size:1rem; padding:12px 14px; border-radius:12px; border:1px solid var(--chip); background:var(--card); color:var(--ink); }}
  .jump button {{ font-size:1rem; padding:0 18px; border:0; border-radius:12px; background:var(--teal); color:#fff; font-weight:700; }}
  .chips {{ display:flex; gap:8px; overflow-x:auto; padding-top:10px; }}
  .chip {{ border:0; background:var(--chip); color:var(--ink); padding:8px 14px; border-radius:999px; font-size:.9rem; white-space:nowrap; }}
  .chip.on {{ background:var(--ink); color:var(--bg); }}
  h2 {{ font-size:1rem; text-transform:uppercase; letter-spacing:.08em; color:var(--muted); margin:22px 4px 10px; }}
  .deal {{ background:var(--card); border-radius:18px; overflow:hidden; margin-bottom:16px; box-shadow:0 2px 10px rgba(0,0,0,.07); }}
  .deal.hit {{ outline:3px solid var(--teal); }}
  .deal img {{ width:100%; aspect-ratio:4/5; object-fit:cover; display:block; background:#ddd; }}
  .body {{ padding:14px 16px 16px; }}
  .num {{ color:var(--muted); font-size:.85rem; font-weight:600; }}
  .title {{ font-size:1.1rem; font-weight:700; margin:4px 0 8px; line-height:1.3; }}
  .price {{ font-weight:800; font-size:1.1rem; }} .was {{ color:var(--muted); text-decoration:line-through; margin-left:6px; }}
  .off {{ display:inline-block; background:#22c55e; color:#fff; font-weight:800; padding:3px 10px; border-radius:999px; font-size:.9rem; }}
  .asof, .ended {{ color:var(--muted); font-size:.8rem; margin-top:6px; }}
  .ended {{ color:#c2410c; }}
  a.shop {{ display:block; text-align:center; margin-top:12px; background:var(--accent); color:#fff; text-decoration:none;
            padding:15px 12px; min-height:52px; border-radius:14px; font-size:1.05rem; font-weight:800; }}
  .empty {{ text-align:center; color:var(--muted); padding:40px 0; }}
  .note {{ color:var(--muted); font-size:.78rem; line-height:1.45; margin:24px 4px 0; }}
</style>
</head>
<body>
<main>
<header>
  <div class="logo">{initial}</div>
  <h1>{brand}</h1>
  <div class="handle">@{handle}</div>
  <p class="tagline">{tagline}</p>
  {follow}
</header>
<div class="tools">
  <form class="jump" onsubmit="jump(event)"><input id="q" inputmode="numeric" placeholder="Jump to deal #" aria-label="Deal number"><button>Go</button></form>
  <div class="chips">{chips}</div>
</div>
{sections}
<p class="note">#ad · {disclosure} Prices and availability are accurate as of the date/time shown and are subject to change. Any price and availability information displayed on Amazon at the time of purchase will apply. Images are illustrations, not the actual product, unless marked otherwise.</p>
</main>
<script>
function jump(e) {{
  e.preventDefault();
  var n = document.getElementById('q').value.replace(/[^0-9]/g, '');
  var el = document.getElementById('deal-' + n);
  document.querySelectorAll('.deal.hit').forEach(function (d) {{ d.classList.remove('hit'); }});
  if (el) {{ el.classList.add('hit'); el.scrollIntoView({{behavior: 'smooth', block: 'start'}}); }}
  else {{ alert('Deal #' + n + ' is no longer listed. Deals stay here for 14 days.'); }}
}}
document.querySelectorAll('.chip').forEach(function (c) {{
  c.onclick = function () {{
    document.querySelectorAll('.chip').forEach(function (x) {{ x.classList.remove('on'); }});
    c.classList.add('on');
    document.querySelectorAll('.deal').forEach(function (d) {{
      d.style.display = (c.dataset.cat === 'all' || d.dataset.cat === c.dataset.cat) ? '' : 'none';
    }});
  }};
}});
if (location.hash.match(/^#\\d+$/)) {{ document.getElementById('q').value = location.hash.slice(1); jump(new Event('submit')); }}
</script>
</body>
</html>
"""


def _card(deal: dict, now: datetime, tz: str) -> str:
    posted = datetime.fromisoformat(deal["posted_at"])
    no = deal.get("deal_no")
    api = deal.get("source", "api") == "api"
    fresh_api = api and now - posted < timedelta(hours=API_PRICE_HOURS)
    title = escape(short_title(deal["title"], 110))
    img = ""
    if deal.get("image_url") and (not api or fresh_api):
        img = f'<img src="{escape(deal["image_url"])}" alt="{title}" loading="lazy">'
    asof = escape(price_timestamp(posted, tz))
    detail = ""
    if fresh_api:
        was = f'<span class="was">{escape(deal["was"])}</span>' if deal.get("was") else ""
        detail = (f'<span class="price">{escape(deal["price"])}</span>{was} '
                  f'<span class="off">{deal["percent_off"]}% off</span><div class="asof">Price as of {asof}</div>')
    elif deal.get("percent_off"):
        detail = f'<span class="off">{deal["percent_off"]}% off</span><div class="asof">Discount as of {asof}</div>'
    if now - posted > timedelta(days=STALE_DAYS):
        detail += '<div class="ended">Posted a while ago, so this deal may have ended. Check the current price.</div>'
    button = "Shop on Amazon" if fresh_api else "See today's price on Amazon"
    cat = escape(deal.get("category") or "")
    head = f"Deal #{no}" if no else "Deal"
    return f"""<div class="deal" id="deal-{no or ''}" data-cat="{cat}">
  {img}
  <div class="body">
    <div class="num">{head} · {cat}</div>
    <div class="title">{title}</div>
    {detail}
    <a class="shop" href="{escape(deal['url'])}" rel="sponsored nofollow noopener" target="_blank">{button}</a>
  </div>
</div>"""


def _jsonld(name: str, url: str, deals: list[dict]) -> str:
    """ItemList of the deals (no prices: manual deals carry none, API prices expire in 24h)."""
    import json
    items = [{"@type": "ListItem", "position": i + 1, "name": short_title(d["title"], 110),
              "url": f"{url}#deal-{d.get('deal_no', '')}", **({"image": d["image_url"]} if d.get("image_url") and d.get("source") == "manual" else {})}
             for i, d in enumerate(deals[:30])]
    data = {"@context": "https://schema.org", "@graph": [
        {"@type": "WebSite", "name": name, "url": url},
        {"@type": "ItemList", "name": f"{name}: unique tech finds", "itemListElement": items}]}
    return json.dumps(data).replace("</", "<\\/")


def _write_seo_files(out_dir: Path, url: str, now: datetime) -> None:
    (out_dir / "robots.txt").write_text(f"User-agent: *\nAllow: /\nSitemap: {url}sitemap.xml\n")
    (out_dir / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        f"<url><loc>{url}</loc><lastmod>{now.date().isoformat()}</lastmod><changefreq>daily</changefreq></url></urlset>\n")


def build_site(state: dict, now: datetime, tz: str, path: Path = PAGE_PATH,
               brand: dict | None = None, handle: str = "", site_url: str = "") -> int:
    brand = brand or {}
    live = [p for p in state.get("posted", [])
            if p.get("url") and not p.get("removed")
            and datetime.fromisoformat(p["posted_at"]) >= now - timedelta(days=KEEP_DAYS)]
    # one entry per deal (a deal can appear in a Reel and again in a carousel)
    seen, unique = set(), []
    for p in sorted(live, key=lambda p: p["posted_at"], reverse=True):
        key = p.get("deal_no") or p["asin"]
        if key not in seen:
            seen.add(key)
            unique.append(p)
    today = [p for p in unique if datetime.fromisoformat(p["posted_at"]) >= now - timedelta(hours=24)]
    earlier = [p for p in unique if p not in today]
    sections = ""
    if today:
        sections += "<h2>Today</h2>\n" + "\n".join(_card(d, now, tz) for d in today)
    if earlier:
        sections += "\n<h2>Earlier</h2>\n" + "\n".join(_card(d, now, tz) for d in earlier)
    if not sections:
        sections = '<p class="empty">New finds are posted every day. Check back soon!</p>'
    cats = list(dict.fromkeys(d.get("category") for d in unique if d.get("category")))
    chips = '<button class="chip on" data-cat="all">All</button>' + "".join(
        f'<button class="chip" data-cat="{escape(c)}">{escape(c)}</button>' for c in cats)
    name = brand.get("name") or "Today's Amazon Deals"
    follow = (f'<a class="follow" href="https://www.instagram.com/{escape(handle)}/">Follow on Instagram</a>'
              if handle else "")
    path.parent.mkdir(parents=True, exist_ok=True)
    url = site_url or brand.get("site_url") or ""
    if url and not url.endswith("/"):
        url += "/"
    if url:
        _write_seo_files(path.parent, url, now)
    first_img = next((d["image_url"] for d in unique if d.get("image_url") and d.get("source") == "manual"), "")
    desc = brand.get("tagline") or "Unique tech finds on Amazon."
    path.write_text(TEMPLATE.format(
        description=escape(f"{desc} Gadgets and home tech, each with a deal number from our Instagram posts."),
        url=escape(url), og_image=f'<meta property="og:image" content="{escape(first_img)}">' if first_img else "",
        jsonld=_jsonld(name, url, unique),
        brand=escape(name), initial=escape(name[:1].upper()), handle=escape(handle or ""),
        tagline=escape(brand.get("tagline", "")), follow=follow, chips=chips, sections=sections,
        disclosure=escape(DISCLOSURE)))
    return len(unique)
