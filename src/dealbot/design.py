"""Instagram-style deal graphics, 1080x1350 (4:5 portrait, the largest feed size).

Look: full-bleed image with a dark gradient for legibility, Poppins type,
yellow eyebrow, white headline, green discount badge, white CTA pill.
Fonts: Poppins (SIL Open Font License, see assets/fonts/OFL.txt).
"""
from __future__ import annotations

from pathlib import Path

from .config import ROOT

W, H = 1080, 1350
FONTS = ROOT / "assets" / "fonts"
WHITE = (255, 255, 255)
INK = (17, 17, 17)
YELLOW = (255, 209, 102)
GREEN = (34, 197, 94)
MUTED = (215, 215, 215)
# Two-stop gradients for text-only cards, per category
GRADIENTS = {
    "home": ((255, 126, 95), (254, 180, 123)),
    "electronics": ((71, 118, 230), (142, 84, 233)),
}
DEFAULT_GRADIENT = ((17, 153, 142), (56, 239, 125))
MARGIN = 64


def font(weight: str, size: int):
    from PIL import ImageFont
    try:
        return ImageFont.truetype(str(FONTS / f"Poppins-{weight}.ttf"), size)
    except OSError:
        return ImageFont.load_default(size=size)


def _wrap(draw, text: str, fnt, max_w: int) -> list[str]:
    lines, cur = [], ""
    for word in text.split():
        trial = f"{cur} {word}".strip()
        if draw.textlength(trial, font=fnt) <= max_w:
            cur = trial
        else:
            if cur:
                lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines


def _fit_title(draw, text: str, max_w: int, max_lines: int = 3):
    for size in (76, 68, 60, 54, 48):
        fnt = font("Bold", size)
        lines = _wrap(draw, text, fnt, max_w)
        if len(lines) <= max_lines:
            return fnt, lines, size
    fnt = font("Bold", 48)
    lines = _wrap(draw, text, fnt, max_w)[:max_lines]
    lines[-1] = lines[-1].rstrip(",.;:") + "…"
    return fnt, lines, 48


def _spaced(draw, xy, text, fnt, fill, spacing=3):
    x, y = xy
    for ch in text:
        draw.text((x, y), ch, font=fnt, fill=fill)
        x += draw.textlength(ch, font=fnt) + spacing


def _vertical_shade(img, start: float, max_alpha: int):
    from PIL import Image
    shade = Image.new("L", (1, H), 0)
    top = int(H * start)
    for y in range(top, H):
        t = (y - top) / max(1, H - top)
        shade.putpixel((0, y), int(max_alpha * (t ** 1.1)))
    shade = shade.resize((W, H))
    black = Image.new("RGBA", (W, H), (0, 0, 0, 255))
    black.putalpha(shade)
    img.alpha_composite(black)


def _gradient(c1, c2):
    from PIL import Image
    base = Image.new("RGB", (W, H), c1)
    top = Image.new("RGB", (W, H), c2)
    base.paste(top, (0, 0), Image.linear_gradient("L").resize((W, H)))
    return base.convert("RGBA")


def _overlay(img, draw_fn):
    """Draw semi-transparent shapes on their own layer, then blend them in."""
    from PIL import Image, ImageDraw
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    draw_fn(ImageDraw.Draw(layer))
    img.alpha_composite(layer)


def _badge(img, pct: int):
    from PIL import ImageDraw
    r = 120
    cx, cy = W - MARGIN - r, MARGIN + r
    _overlay(img, lambda o: o.ellipse([cx - r + 4, cy - r + 8, cx + r + 4, cy + r + 8], fill=(0, 0, 0, 60)))
    d = ImageDraw.Draw(img)
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=GREEN + (255,))
    big, small = font("ExtraBold", 84), font("SemiBold", 40)
    t1, t2 = f"{pct}%", "OFF"
    d.text((cx - d.textlength(t1, font=big) / 2, cy - 78), t1, font=big, fill=WHITE)
    d.text((cx - d.textlength(t2, font=small) / 2, cy + 18), t2, font=small, fill=WHITE)


def _pill(d, xy, text, fnt, fill, color, pad_x=34, pad_y=18):
    x, y = xy
    tw = d.textlength(text, font=fnt)
    asc, desc = fnt.getmetrics()
    h = asc + desc + pad_y * 2
    d.rounded_rectangle([x, y, x + tw + pad_x * 2, y + h], radius=h // 2, fill=fill)
    d.text((x + pad_x, y + pad_y), text, font=fnt, fill=color)
    return h


def _short_name(title: str, limit: int = 46) -> str:
    title = " ".join(title.split())
    if len(title) <= limit:
        return title
    return title[:limit].rsplit(" ", 1)[0].rstrip(",;:-–") + "…"


def _bottom_block(img, deal: dict, eyebrow_color=YELLOW, illustrated: bool = False,
                  main: str | None = None, cta: str | None = "Shop now  ·  link in bio", sub: str | None = None):
    """Eyebrow, headline, optional small product-name line, CTA pill and the #ad footer.

    With a hook (growth plan), the headline is the hook and the product name moves to the small line.
    """
    from PIL import ImageDraw
    d = ImageDraw.Draw(img)
    hook = deal.get("hook")
    if main is None:
        main = hook or deal["title"]
    if sub is None and hook:
        sub = _short_name(deal["title"])
    title_fnt, lines, size = _fit_title(d, main, W - 2 * MARGIN)
    line_h = int(size * 1.18)
    cta_h = 92 if cta else 0
    foot_y = H - MARGIN - 28
    cta_y = foot_y - 26 - cta_h
    sub_h = 60 if sub else 0
    title_y = cta_y - (40 if cta else 30) - sub_h - line_h * len(lines)
    eyebrow_y = title_y - 58
    cat = deal.get("category") or "Deal"
    head = f"DEAL #{deal['deal_no']}" if deal.get("deal_no") else "TODAY'S DEAL"
    eyebrow = head if cat.lower() == "deal" else f"{head}  ·  {cat.upper()}"
    _spaced(d, (MARGIN, eyebrow_y), eyebrow, font("SemiBold", 30), eyebrow_color)
    y = title_y
    for line in lines:
        d.text((MARGIN, y), line, font=title_fnt, fill=WHITE)
        y += line_h
    if sub:
        d.text((MARGIN, y + 16), sub, font=font("Medium", 32), fill=MUTED)
    if cta:
        _pill(d, (MARGIN, cta_y), cta, font("Bold", 38), WHITE, INK, pad_x=40, pad_y=20)
    foot = ("#ad  ·  Illustration, not the actual product  ·  Check Amazon for price" if illustrated
            else "#ad  ·  Prices change often, check Amazon for today's price")
    d.text((MARGIN, foot_y), foot,
           font=font("Medium", 24), fill=MUTED)


def render(deal: dict, photo=None):
    """Returns an RGB 1080x1350 image. With `photo`, it fills the frame behind the text."""
    from PIL import Image, ImageDraw, ImageOps
    if photo is not None:
        img = ImageOps.fit(photo.convert("RGB"), (W, H), method=Image.LANCZOS,
                           centering=(0.5, 0.35)).convert("RGBA")
        _vertical_shade(img, start=0.38, max_alpha=235)
    else:
        c1, c2 = GRADIENTS.get((deal.get("category") or "").lower(), DEFAULT_GRADIENT)
        img = _gradient(c1, c2)

        def circles(o):  # soft decorative circles
            o.ellipse([W - 520, -200, W + 200, 520], fill=(255, 255, 255, 40))
            o.ellipse([-260, 420, 380, 1060], fill=(255, 255, 255, 28))
        _overlay(img, circles)
        _vertical_shade(img, start=0.5, max_alpha=120)
    if deal.get("percent_off"):
        _badge(img, int(deal["percent_off"]))
    _bottom_block(img, deal, YELLOW if photo is not None else WHITE, illustrated=photo is not None)
    return img.convert("RGB")


def save(deal: dict, out_dir: Path, photo=None) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{deal['asin']}.jpg"
    render(deal, photo).save(path, "JPEG", quality=92, optimize=True)
    return path


def render_cover(title: str, subtitle: str = "Swipe for today's finds  »", footer: str = "#ad  ·  Links in bio"):
    """Carousel cover slide: brand gradient, big title, swipe hint."""
    from PIL import ImageDraw
    img = _gradient((17, 153, 142), (56, 239, 125))
    _overlay(img, lambda o: (o.ellipse([W - 520, -200, W + 200, 520], fill=(255, 255, 255, 45)),
                             o.ellipse([-260, 760, 380, 1400], fill=(255, 255, 255, 30))))
    d = ImageDraw.Draw(img)
    fnt, lines, size = _fit_title(d, title, W - 2 * MARGIN, max_lines=4)
    big = font("ExtraBold", min(112, size + 36))
    lines = _wrap(d, title, big, W - 2 * MARGIN)[:4]
    line_h = int(big.size * 1.12)
    y = (H - line_h * len(lines)) // 2 - 60
    _spaced(d, (MARGIN, y - 70), "CLICKSNAGSAVE PICKS", font("SemiBold", 32), WHITE)
    for line in lines:
        d.text((MARGIN, y), line, font=big, fill=WHITE)
        y += line_h
    _pill(d, (MARGIN, y + 40), subtitle, font("Bold", 40), WHITE, INK, pad_x=40, pad_y=20)
    d.text((MARGIN, H - MARGIN - 28), footer, font=font("Medium", 26), fill=WHITE)
    return img.convert("RGB")


def render_hook_cover(hook: str, photo=None, swipe: str = "Swipe  »"):
    """Carousel slide 1 (growth plan): the hook over the day's best-looking item."""
    from PIL import Image, ImageDraw, ImageOps
    if photo is None:
        return render_cover(hook, subtitle=swipe)
    img = ImageOps.fit(photo.convert("RGB"), (W, H), method=Image.LANCZOS, centering=(0.5, 0.3)).convert("RGBA")
    _vertical_shade(img, start=0.32, max_alpha=240)
    d = ImageDraw.Draw(img)
    big = font("ExtraBold", 92)
    lines = _wrap(d, hook, big, W - 2 * MARGIN)
    while len(lines) > 4 and big.size > 60:
        big = font("ExtraBold", big.size - 8)
        lines = _wrap(d, hook, big, W - 2 * MARGIN)
    lines = lines[:4]
    line_h = int(big.size * 1.12)
    foot_y = H - MARGIN - 28
    pill_y = foot_y - 26 - 96
    y = pill_y - 44 - line_h * len(lines)
    _spaced(d, (MARGIN, y - 62), "CLICKSNAGSAVE PICKS", font("SemiBold", 30), YELLOW)
    for line in lines:
        d.text((MARGIN, y), line, font=big, fill=WHITE)
        y += line_h
    _pill(d, (MARGIN, pill_y), swipe, font("Bold", 40), WHITE, INK, pad_x=40, pad_y=20)
    d.text((MARGIN, foot_y), "#ad  ·  Illustration, not the actual product  ·  Links in bio",
           font=font("Medium", 24), fill=MUTED)
    return img.convert("RGB")


def render_end_slide(deal_nos: list[int], keyword: str = "LINK"):
    """Last carousel slide: a practical reason to save, plus the deal numbers."""
    from PIL import ImageDraw
    img = _gradient((17, 153, 142), (56, 239, 125))
    _overlay(img, lambda o: (o.ellipse([W - 520, -200, W + 200, 520], fill=(255, 255, 255, 45)),
                             o.ellipse([-260, 760, 380, 1400], fill=(255, 255, 255, 30))))
    d = ImageDraw.Draw(img)
    big = font("ExtraBold", 104)
    lines = _wrap(d, "Save this for gift shopping.", big, W - 2 * MARGIN)
    line_h = int(big.size * 1.12)
    nums_preview = "  ".join(f"#{n}" for n in deal_nos if n)
    num_lines = len(_wrap(d, f"Deals {nums_preview}", font("Bold", 52), W - 2 * MARGIN)[:3]) if nums_preview else 0
    block = 70 + line_h * len(lines) + (30 + 66 * num_lines) + 40 + 96
    y = (H - block) // 2 + 40
    _spaced(d, (MARGIN, y - 70), "BEFORE YOU GO", font("SemiBold", 32), WHITE)
    for line in lines:
        d.text((MARGIN, y), line, font=big, fill=WHITE)
        y += line_h
    nums = "  ".join(f"#{n}" for n in deal_nos if n)
    if nums:
        y += 30
        for line in _wrap(d, f"Deals {nums}", font("Bold", 52), W - 2 * MARGIN)[:3]:
            d.text((MARGIN, y), line, font=font("Bold", 52), fill=WHITE)
            y += 66
    _pill(d, (MARGIN, y + 40), f"Links in bio  ·  or comment {keyword}", font("Bold", 40), WHITE, INK, pad_x=40, pad_y=20)
    d.text((MARGIN, H - MARGIN - 28), "#ad  ·  As an Amazon Associate we earn from qualifying purchases",
           font=font("Medium", 24), fill=WHITE)
    return img.convert("RGB")


HOW_TO_SHOP_STEPS = [
    "Find the deal number on the post",
    "Tap the link in our bio",
    "Tap that deal number to open it on Amazon",
]


def render_how_to_shop(page: str = "rretsof21.github.io/amazon-deals-instagram",
                       keyword: str = "LINK"):
    """Pinned explainer post: how to get from a post to the Amazon listing."""
    from PIL import ImageDraw
    img = _gradient((71, 118, 230), (142, 84, 233))
    _overlay(img, lambda o: (o.ellipse([W - 520, -200, W + 200, 520], fill=(255, 255, 255, 40)),
                             o.ellipse([-260, 820, 380, 1460], fill=(255, 255, 255, 28))))
    d = ImageDraw.Draw(img)
    y = 150
    _spaced(d, (MARGIN, y), "CLICKSNAGSAVE", font("SemiBold", 34), YELLOW)
    y += 70
    big = font("ExtraBold", 108)
    for line in ("How to shop", "our deals"):
        d.text((MARGIN, y), line, font=big, fill=WHITE)
        y += 122
    y += 50
    num_f, step_f = font("ExtraBold", 48), font("SemiBold", 44)
    for i, step in enumerate(HOW_TO_SHOP_STEPS, 1):
        d.ellipse([MARGIN, y, MARGIN + 84, y + 84], fill=WHITE)
        tw = d.textlength(str(i), font=num_f)
        d.text((MARGIN + 42 - tw / 2, y + 12), str(i), font=num_f, fill=INK)
        lines = _wrap(d, step, step_f, W - 2 * MARGIN - 120)
        ty = y + (84 - len(lines) * 56) // 2 + 4
        for line in lines:
            d.text((MARGIN + 120, ty), line, font=step_f, fill=WHITE)
            ty += 56
        y += max(84, len(lines) * 56) + 54
    y += 10
    _pill(d, (MARGIN, y), f"Or comment {keyword} and we'll DM you the link", font("Bold", 36),
          WHITE, INK, pad_x=36, pad_y=20)
    d.text((MARGIN, H - MARGIN - 70), page, font=font("Medium", 30), fill=WHITE)
    d.text((MARGIN, H - MARGIN - 28), "#ad  ·  As an Amazon Associate we earn from qualifying purchases",
           font=font("Medium", 24), fill=MUTED)
    return img.convert("RGB")
