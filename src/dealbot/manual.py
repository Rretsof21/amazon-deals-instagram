"""Manual mode: you paste Amazon affiliate links; the pipeline makes a
"Deal alert" graphic and posts it. Used until the account qualifies for the
Creators API (10 sales in 30 days).

Amazon only allows prices and product images that come from its API, so
manual posts show neither: the graphic is our own design and the caption
sends people to Amazon for the current price.
"""
from __future__ import annotations

import hashlib
import re
import time
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from .config import ROOT

CARDS_DIR = ROOT / "docs" / "cards"
PHOTOS_DIR = ROOT / "data" / "photos"  # raw illustrations, kept for Reels until posted
EXAMPLE_LINK = "https://amzn.to/EXAMPLE"
AMAZON_HOSTS = ("amazon.com", "amzn.to", "amzn.com", "a.co", "link.amazon")
SHORT_HOSTS = ("amzn.to", "a.co", "link.amazon")
DEFAULT_TITLE = "Today's Amazon find"
TRUSTED = {"OWNER", "MEMBER", "COLLABORATOR"}


def render_manual_issue(max_deals: int, categories: list[str], *, owner: str = "", repo: str = "",
                        instagram: str = "", queue: list | None = None, recent_posts: list | None = None,
                        stale_discount_posts: list | None = None, slots: list | None = None,
                        tz_label: str = "") -> str:
    """The 7 AM morning checklist: everything needed for the day, with links."""
    queue, recent_posts, stale = queue or [], recent_posts or [], stale_discount_posts or []
    cats = " or ".join(categories)
    site = site_base_url(repo) if repo else ""
    out = []
    if owner:
        out += [f"Good morning @{owner}! Here's today's 5-minute deal routine.", ""]
    out += [
        "## Today's steps",
        "",
        f"1. **Find 3 to {max_deals} deals** on [Amazon Today's Deals](https://www.amazon.com/deals) "
        "(or the **Deals** tab in the Amazon app). Theme: **unique tech finds**, gadgets people haven't seen "
        "and would send to a friend. 30%+ off, 4+ stars.",
        "2. **Copy each link**: in the app tap **Share → Copy**; on a computer use the **SiteStripe** bar "
        "(Get Link → Text). Your tracking tag is included automatically.",
        f"3. **Paste them as a comment below**, one per line (up to {max_deals}), with a **short name** (required) "
        "and the % off. Deal 1 posts at 9 AM, deal 2 is the 1 PM Reel, and the rest go into the 6 PM carousel. "
        "Through the day each deal also gets a Story and a Facebook/Threads post, about one an hour. "
        "Put your best finds first.",
        "",
        "```",
        *[f"LINK | short product name | 30% | {categories[k % len(categories)]}" for k in range(min(3, max_deals))],
        "```",
        f"   The name is needed for the graphic and caption (from the app's share text it's picked up "
        f"automatically). Category: {cats} (default {categories[0] if categories else 'none'}). "
        "No dollar prices (Amazon only allows prices from its API).",
        "4. **Close this issue** (Close as completed). A bot comment confirms what was queued, "
        "and the graphics appear in the "
        + (f"[cards folder](https://github.com/{repo}/tree/main/docs/cards)." if repo else "cards folder."),
        "",
        f"Example: `{EXAMPLE_LINK} | Mini projector that fits in your pocket | 35% | {categories[0] if categories else 'Gadgets'}`",
        "",
        "## Status",
        "",
    ]
    if slots:
        out.append(f"- **Posting times:** {', '.join(slots)} {tz_label}. One queued deal per slot.")
    if queue:
        out.append(f"- **Already queued:** {len(queue)} deal(s): "
                   + "; ".join(d["title"][:40] for d in queue[:6]))
    else:
        out.append("- **Queue is empty**, so nothing posts today until you add deals.")
    if recent_posts:
        out.append("- **Posted in the last 24h:** " + ", ".join(
            f"[{p['title'][:30]}]({p['permalink']})" if p.get("permalink") else p["title"][:30]
            for p in recent_posts))
    if stale:
        out += ["- **Check these older posts**: they mention a % off. If the deal has ended, archive the "
                "post in Instagram (Amazon requires removing expired promotions): " + ", ".join(
                    f"[{p['title'][:30]}]({p['permalink']})" for p in stale if p.get("permalink"))]
    links = []
    if instagram:
        links.append(f"[Instagram @{instagram}](https://www.instagram.com/{instagram}/)")
    if site:
        links.append(f"[Link-in-bio page]({site})")
    if repo:
        links += [f"[Workflow runs](https://github.com/{repo}/actions)",
                  f"[Settings / secrets](https://github.com/{repo}/settings/secrets/actions)"]
    if links:
        out += ["", "**Links:** " + " · ".join(links)]
    out += ["", "_Closing as *not planned* posts nothing. If this issue is still open tomorrow morning, any "
            "links in it are queued automatically and a fresh checklist opens._", "", "<!-- dealbot-manual -->"]
    return "\n".join(out)


def _is_amazon(url: str) -> bool:
    host = (urlsplit(url).hostname or "").lower()
    return any(host == h or host.endswith("." + h) for h in AMAZON_HOSTS)


def ensure_tag(url: str, partner_tag: str | None) -> str | None:
    """Return the link with your tracking tag, or None if it can't be an affiliate link."""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if host in SHORT_HOSTS:
        return url  # Amazon's own short links from SiteStripe already carry your tag
    query = dict(parse_qsl(parts.query))
    if query.get("tag"):
        return url
    if not partner_tag:
        return None
    query["tag"] = partner_tag
    return urlunsplit(parts._replace(query=urlencode(query)))


PCT_RE = re.compile(r"-?\s*(\d{1,3})\s*(?:%\s*(?:off)?)?", re.I)  # "35%", "35% off" or a bare "35"
URL_RE = re.compile(r"https?://[^\s|<>()\[\]`\"']+")
FILLER_RE = re.compile(r"^(check out|found this|look at|i found|shop|see|deal)\b.*\b(amazon|deal|this)\W*$", re.I)


def clean_name(text: str) -> str:
    """Turn Amazon share text like 'Amazon.com: Ninja Air Fryer, Grey : Home & Kitchen' into a name."""
    text = text.strip().strip("-*•>").strip().strip("\"'“”").strip()
    text = re.sub(r"^amazon(\.com)?\s*:\s*", "", text, flags=re.I)
    if " : " in text:  # drop the trailing ': Category' Amazon adds to page titles
        text = text.split(" : ")[0]
    text = re.sub(r"\s*[-|:]\s*$", "", text)
    return " ".join(text.split())[:120]


def name_from_url(url: str) -> str:
    """amazon.com/JBL-Clip-Ultra-Portable-Waterproof/dp/B0CT... -> 'JBL Clip Ultra Portable Waterproof'."""
    m = re.search(r"amazon\.[a-z.]+/([^/?#]+)/(?:dp|gp/product)/[A-Z0-9]{10}", url)
    if not m or m.group(1).lower() in ("dp", "gp", "-"):
        return ""
    words = [w for w in re.split(r"[-_+]+", m.group(1)) if w]
    return " ".join(words)[:120]


def _usable_context(line: str) -> bool:
    line = line.strip()
    return bool(line) and not URL_RE.search(line) and not line.startswith(("#", "<!--", "`", "Format:")) \
        and not FILLER_RE.match(line)


def parse_manual_lines(texts: list[str], categories: list[str], partner_tag: str | None,
                       limit: int | None) -> tuple[list[dict], list[str]]:
    """Accepts any of these, one deal per link:
         https://link.amazon/xxx | Product name | Category
         https://link.amazon/xxx
         Product name https://a.co/d/xxx              (Amazon app share text)
         Check out this deal on Amazon / Product name / https://a.co/d/xxx   (multi-line share text)
    """
    deals, problems, seen = [], [], set()
    canon = {c.lower(): c for c in categories}
    for text in texts:
        lines = (text or "").splitlines()
        for i, line in enumerate(lines):
            m = URL_RE.search(line)
            if not m:
                continue
            url = m.group(0).rstrip(".,")
            if url == EXAMPLE_LINK or url in seen:
                continue
            before, after = line[:m.start()], line[m.end():]
            if before.endswith("]("):  # a link in the checklist text itself, not a pasted deal
                continue
            name, cat = "", ""
            pct = None
            if "|" in after:
                for field in (x.strip() for x in after.split("|")[1:]):
                    pm = PCT_RE.fullmatch(field)
                    if pm:
                        pct = int(pm.group(1))
                    elif field.lower() in canon and not cat:
                        cat = field
                    elif field and not name:
                        name = " ".join(field.split())[:160]
            if not name and before.strip():
                name = clean_name(before)
            if not name:  # look a couple of lines up for the product name
                for j in range(i - 1, max(-1, i - 4), -1):
                    if _usable_context(lines[j]):
                        name = clean_name(lines[j])
                        break
                    if URL_RE.search(lines[j]):
                        break
            if not name:
                name = name_from_url(url)
            seen.add(url)
            if not name:
                problems.append(f"No product name for {url}, so it was skipped. Add one: `{url} | short name | 35%`")
                continue
            if not _is_amazon(url):
                problems.append(f"Not an Amazon link: {url}")
                continue
            tagged = ensure_tag(url, partner_tag)
            if not tagged:
                problems.append(f"No affiliate tag in {url}. Use the SiteStripe or app share link instead.")
                continue
            category = canon.get(cat.strip().lower(), cat.strip().title() or (categories[0] if categories else "Deal"))
            deal_id = "m" + hashlib.sha1(tagged.encode()).hexdigest()[:10]
            if pct is not None and not 1 <= pct <= 95:
                problems.append(f"Ignored discount {pct}% for {url}: use a number from 1 to 95.")
                pct = None
            deal = {"asin": deal_id, "source": "manual", "title": name or DEFAULT_TITLE,
                    "url": tagged, "category": category}
            if pct:
                deal["percent_off"] = pct
            deals.append(deal)
    if limit is not None and len(deals) > limit:
        problems.append(f"Only the first {limit} deals were queued.")
        deals = deals[:limit]
    return deals, problems


# ------------------------------------------------------------------ graphics
def make_photo_card(deal: dict, photo, out_dir: Path = CARDS_DIR) -> Path:
    """Instagram-style 1080x1350 graphic with the AI illustration filling the frame."""
    from . import design
    return design.save(deal, out_dir, photo)


def make_card(deal: dict, out_dir: Path = CARDS_DIR) -> Path:
    """Instagram-style 1080x1350 graphic on a colour gradient (no image)."""
    from . import design
    return design.save(deal, out_dir)


def site_base_url(repo: str) -> str:
    owner, name = repo.split("/", 1)
    return f"https://{owner.lower()}.github.io/{name}/"


def card_url(repo: str, deal_id: str, branch: str = "main") -> str:
    """Graphics are served straight from the (public) repo, so posting never
    waits on a GitHub Pages deploy."""
    return f"https://raw.githubusercontent.com/{repo}/{branch}/docs/cards/{deal_id}.jpg"


def cleanup_cards(state: dict, out_dir: Path = CARDS_DIR) -> None:
    keep = {d["asin"] for d in state.get("queue", []) + state.get("posted", []) if not d.get("removed")}
    if out_dir.exists():  # carousel covers are kept for 3 days
        cutoff = time.time() - 3 * 86400
        keep |= {f.stem for f in out_dir.glob("cover-*.jpg") if f.stat().st_mtime > cutoff}
    queued = {d["asin"] for d in state.get("queue", []) + state.get("drip", [])}
    if PHOTOS_DIR.exists():
        for f in PHOTOS_DIR.glob("*.jpg"):
            if f.stem not in queued:
                f.unlink()
    if out_dir.exists():
        for f in out_dir.glob("*.jpg"):
            if f.stem not in keep:
                f.unlink()


def save_photo(deal: dict, photo, out_dir: Path | None = None) -> Path:
    out_dir = out_dir or PHOTOS_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{deal['asin']}.jpg"
    photo.convert("RGB").save(path, "JPEG", quality=90)
    return path


def load_photo(deal: dict, out_dir: Path | None = None):
    from PIL import Image
    path = (out_dir or PHOTOS_DIR) / f"{deal['asin']}.jpg"
    return Image.open(path).convert("RGB") if path.exists() else None


def make_cover(title: str, cover_id: str, out_dir: Path | None = None) -> Path:
    """Carousel cover slide, saved next to the deal cards so it has a public URL."""
    from . import design
    out_dir = out_dir or CARDS_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{cover_id}.jpg"
    design.render_cover(title).save(path, "JPEG", quality=92, optimize=True)
    return path
