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
import textwrap
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from .config import ROOT

CARDS_DIR = ROOT / "docs" / "cards"
EXAMPLE_LINK = "https://amzn.to/EXAMPLE"
# A link, optionally followed by "| product name" and "| category".
LINE_RE = re.compile(r"(https?://[^\s|<>()\[\]`]+)[ \t]*(?:\|[ \t]*([^|\n]*?)[ \t]*)?(?:\|[ \t]*([^|\n]*?)[ \t]*)?$", re.M)
AMAZON_HOSTS = ("amazon.com", "amzn.to", "amzn.com", "a.co", "link.amazon")
SHORT_HOSTS = ("amzn.to", "a.co", "link.amazon")
DEFAULT_TITLE = "Today's Amazon find"
TRUSTED = {"OWNER", "MEMBER", "COLLABORATOR"}


def render_manual_issue(max_deals: int, categories: list[str]) -> str:
    cats = " or ".join(categories)
    return "\n".join([
        f"Paste up to {max_deals} deals below, **one per line**, then **close this issue** (Close as completed).",
        "You can edit this issue or add a comment. Closing as *not planned* posts nothing.",
        "",
        f"Format: `link | product name | category ({cats})`. Name and category are optional",
        "but make the post much better: the name goes on the graphic.",
        "",
        "Get each link from the **SiteStripe** bar at the top of the Amazon product page (Get Link → Text).",
        "",
        "Example (ignored):",
        f"`{EXAMPLE_LINK} | Ninja 4-Quart Air Fryer | Home`",
        "",
        "### Your deals",
        "",
        "",
        "<!-- dealbot-manual -->",
    ])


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


def parse_manual_lines(texts: list[str], categories: list[str], partner_tag: str | None,
                       limit: int) -> tuple[list[dict], list[str]]:
    deals, problems, seen = [], [], set()
    canon = {c.lower(): c for c in categories}
    for text in texts:
        for url, name, cat in LINE_RE.findall(text or ""):
            url = url.rstrip(".,")
            if url == EXAMPLE_LINK or url in seen:
                continue
            seen.add(url)
            if not _is_amazon(url):
                problems.append(f"Not an Amazon link: {url}")
                continue
            tagged = ensure_tag(url, partner_tag)
            if not tagged:
                problems.append(f"No affiliate tag in {url}. Use the SiteStripe link instead.")
                continue
            name = " ".join(name.split())[:120] or DEFAULT_TITLE
            category = canon.get((cat or "").strip().lower(), (cat or "").strip().title() or "Deal")
            deal_id = "m" + hashlib.sha1(tagged.encode()).hexdigest()[:10]
            deals.append({"asin": deal_id, "source": "manual", "title": name, "url": tagged,
                          "category": category})
    if len(deals) > limit:
        problems.append(f"Only the first {limit} deals were queued.")
        deals = deals[:limit]
    return deals, problems


# ------------------------------------------------------------------ graphics
PALETTE = {"electronics": ((20, 33, 61), (252, 163, 17)), "home": ((38, 70, 83), (233, 196, 106))}
DEFAULT_COLORS = ((45, 45, 45), (228, 87, 46))
FONT_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
FONT_REG = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"


def _font(path: str, size: int):
    from PIL import ImageFont
    try:
        return ImageFont.truetype(path, size)
    except OSError:
        return ImageFont.load_default(size=size)


def make_card(deal: dict, out_dir: Path = CARDS_DIR) -> Path:
    """1080x1080 JPEG 'Deal alert' graphic. No Amazon images or prices."""
    from PIL import Image, ImageDraw

    bg, accent = PALETTE.get(deal["category"].lower(), DEFAULT_COLORS)
    img = Image.new("RGB", (1080, 1080), bg)
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, 1080, 18], fill=accent)
    d.rectangle([0, 1062, 1080, 1080], fill=accent)
    d.text((80, 120), "DEAL ALERT", font=_font(FONT_BOLD, 110), fill=accent)
    d.text((84, 260), deal["category"].upper(), font=_font(FONT_REG, 44), fill=(220, 220, 220))
    title_font = _font(FONT_BOLD, 64)
    lines = textwrap.wrap(deal["title"], width=24)[:5]
    y = 380
    for line in lines:
        d.text((80, y), line, font=title_font, fill=(255, 255, 255))
        y += 84
    d.rounded_rectangle([80, 860, 470, 960], radius=24, fill=accent)
    d.text((112, 880), "Link in bio", font=_font(FONT_BOLD, 56), fill=bg)
    d.text((80, 990), "#ad · Check Amazon for today's price", font=_font(FONT_REG, 32), fill=(200, 200, 200))
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{deal['asin']}.jpg"
    img.save(path, "JPEG", quality=90)
    return path


def site_base_url(repo: str) -> str:
    owner, name = repo.split("/", 1)
    return f"https://{owner.lower()}.github.io/{name}/"


def card_url(repo: str, deal_id: str, branch: str = "main") -> str:
    """Graphics are served straight from the (public) repo, so posting never
    waits on a GitHub Pages deploy."""
    return f"https://raw.githubusercontent.com/{repo}/{branch}/docs/cards/{deal_id}.jpg"


def cleanup_cards(state: dict, out_dir: Path = CARDS_DIR) -> None:
    keep = {d["asin"] for d in state.get("queue", []) + state.get("posted", [])}
    if out_dir.exists():
        for f in out_dir.glob("*.jpg"):
            if f.stem not in keep:
                f.unlink()
