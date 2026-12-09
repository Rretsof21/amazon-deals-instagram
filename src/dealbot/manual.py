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
        "One line per deal: `link | description | % off | category`",
        f"Everything after the link is optional and can be in any order. Category: {cats}.",
        f"Example: `{EXAMPLE_LINK} | Ninja 4-Quart Air Fryer, crisps with little oil | 35% | Home`",
        "A bare amazon.com link or Amazon app share text also works (the name is read from it).",
        "",
        "On a computer, the **SiteStripe** bar at the top of a product page (Get Link → Text) works too.",
        "",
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


PCT_RE = re.compile(r"-?\s*(\d{1,3})\s*%\s*(?:off)?", re.I)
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
                       limit: int) -> tuple[list[dict], list[str]]:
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
            if not _is_amazon(url):
                problems.append(f"Not an Amazon link: {url}")
                continue
            tagged = ensure_tag(url, partner_tag)
            if not tagged:
                problems.append(f"No affiliate tag in {url}. Use the SiteStripe or app share link instead.")
                continue
            category = canon.get(cat.strip().lower(), cat.strip().title() or "Deal")
            deal_id = "m" + hashlib.sha1(tagged.encode()).hexdigest()[:10]
            if pct is not None and not 1 <= pct <= 95:
                problems.append(f"Ignored discount {pct}% for {url}: use a number from 1 to 95.")
                pct = None
            deal = {"asin": deal_id, "source": "manual", "title": name or DEFAULT_TITLE,
                    "url": tagged, "category": category}
            if pct:
                deal["percent_off"] = pct
            deals.append(deal)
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


def make_photo_card(deal: dict, photo, out_dir: Path = CARDS_DIR) -> Path:
    """1080x1080 JPEG: AI illustration on top, deal panel below."""
    from PIL import Image, ImageDraw, ImageOps

    bg, accent = PALETTE.get(deal["category"].lower(), DEFAULT_COLORS)
    img = Image.new("RGB", (1080, 1080), bg)
    top = ImageOps.fit(photo, (1080, 640), method=Image.LANCZOS, centering=(0.5, 0.5))
    img.paste(top, (0, 0))
    d = ImageDraw.Draw(img)
    # "Illustration" tag so the image is never mistaken for the real product
    tag_font = _font(FONT_REG, 28)
    tag_w = d.textlength("Illustration", font=tag_font)
    d.rounded_rectangle([24, 24, 24 + tag_w + 36, 72], radius=12, fill=(0, 0, 0))
    d.text((42, 32), "Illustration", font=tag_font, fill=(255, 255, 255))
    d.rectangle([0, 640, 1080, 652], fill=accent)
    head_font = _font(FONT_BOLD, 56)
    d.text((64, 680), "DEAL ALERT", font=head_font, fill=accent)
    cat_x = 64 + d.textlength("DEAL ALERT", font=head_font) + 28
    d.text((cat_x, 696), deal["category"].upper(), font=_font(FONT_REG, 34), fill=(220, 220, 220))
    title_font = _font(FONT_BOLD, 46)
    y = 780
    for line in textwrap.wrap(deal["title"], width=36)[:3]:
        d.text((64, y), line, font=title_font, fill=(255, 255, 255))
        y += 56
    _discount_badge(d, deal, (1080 - 64, 680))
    d.rounded_rectangle([64, 952, 384, 1032], radius=20, fill=accent)
    d.text((92, 966), "Link in bio", font=_font(FONT_BOLD, 44), fill=bg)
    d.text((412, 980), "#ad · Check Amazon for today's price", font=_font(FONT_REG, 28), fill=(200, 200, 200))
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{deal['asin']}.jpg"
    img.save(path, "JPEG", quality=90)
    return path


GREEN = (46, 204, 113)


def _discount_badge(d, deal: dict, top_right: tuple[int, int], size: int = 56) -> None:
    """Green 'NN% OFF' pill anchored at its top-right corner."""
    pct = deal.get("percent_off")
    if not pct:
        return
    font = _font(FONT_BOLD, size)
    text = f"{pct}% OFF"
    w = d.textlength(text, font=font)
    x1, y0 = top_right
    x0 = x1 - w - 48
    d.rounded_rectangle([x0, y0, x1, y0 + size + 28], radius=18, fill=GREEN)
    d.text((x0 + 24, y0 + 10), text, font=font, fill=(255, 255, 255))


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
    _discount_badge(d, deal, (1000, 250), size=64)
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
