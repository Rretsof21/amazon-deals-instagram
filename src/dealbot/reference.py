"""Reference-photo pictures: find a web photo of the exact product, describe it in words, draw from the words.

The reference photo is only shown to the vision model. It is never saved, posted or passed to the
image model, so what gets posted is a new illustration, not an edited copy of someone's photo.
Photos from Amazon are skipped (Associates rules don't allow reusing Amazon product images).

Photo search uses the Brave Search API (official API; free monthly credit covers ~1,000 searches).
Set the repo secret BRAVE_API_KEY to turn it on. Without it, or when any step fails, the caller
falls back to the title-only method.
"""
from __future__ import annotations

import base64
import io
import os
import re

import requests

SEARCH_URL = "https://api.search.brave.com/res/v1/images/search"
UA = {"User-Agent": "Mozilla/5.0 (compatible; dealbot/1.0)"}
BLOCKED = ("amazon.", "media-amazon.com", "ssl-images-amazon.com", "amzn.", "a.co/", "ebayimg.", "pinimg.", "aliexpress", "temu.")
MAX_CANDIDATES = 4
DESCRIBE = ("This should be a product photo of a {subject}. If it does not clearly show one {subject} as the main "
            "subject, reply only NONE. Otherwise describe only the physical {subject} so an artist could draw it "
            "without seeing it: overall shape and proportions, exact colours and finish, materials, screen, buttons, "
            "ports, stand or strap. Do not mention brand names, logos, text, people or the background. "
            "Two or three sentences.")
STOP = {"the", "and", "for", "with", "new", "newest", "model", "pack", "inch", "of", "in", "a", "an", "by"}


def configured() -> bool:
    return bool(os.environ.get("BRAVE_API_KEY", "").strip())


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", text.lower())


def model_tokens(title: str) -> list[str]:
    """Brand plus model words that a matching photo's page title must contain.

    "WOLFBOX MegaFlow 50 Compressed Air Duster" -> ["wolfbox", "megaflow", "50"]
    Empty when the title has no brand/model (then no reference is used).
    """
    head = re.split(r"\s[-–|:(]\s?|,|\s(?:for|with)\s", title, maxsplit=1)[0]
    words = [w for w in re.findall(r"[A-Za-z0-9][A-Za-z0-9+.\-]*", head)]
    if not words:
        return []
    brand = words[0]
    if brand.lower() in STOP or not (brand[0].isupper() or brand[0].isdigit()):
        return []
    tokens = [brand]
    for w in words[1:]:
        if w.lower() in STOP or w.lower() in _GENERIC:
            continue
        # model-ish: has a digit, or is a capitalised/mixed-case name word (not a generic lowercase noun)
        if re.search(r"\d", w) or w[0].isupper():
            tokens.append(w)
        if len(tokens) >= 4:
            break
    if tokens[0].lower() == "amazon":  # Echo, Kindle, Fire: other sites often leave "Amazon" out
        tokens = tokens[1:]
    tokens = [_norm(t) for t in tokens if _norm(t)]
    return tokens if len(tokens) >= 2 else []


# Capitalised words in titles that describe the product type rather than the model.
_GENERIC = {"smart", "digital", "wireless", "bluetooth", "portable", "cordless", "electric", "compressed", "air",
            "duster", "speaker", "smartwatch", "watch", "headphones", "earbuds", "display", "camera", "tracker",
            "health", "fitness", "premium", "gen", "generation", "2-in-1", "3-in-1", "4-in-1", "deep",
            "tissue", "massage", "gun", "laser", "tape", "measure", "microscope", "screwdriver", "recorder",
            "voice", "note", "meeting", "computer", "retro", "pc-style", "pixel", "screen", "night", "vision",
            "goggles", "binoculars", "adult", "keys", "finder", "item", "locator", "phone", "lcd", "coin", "4k"}


def matches(result_title: str, tokens: list[str]) -> bool:
    text = _norm(result_title)
    return bool(tokens) and all(t in text for t in tokens)


def search(title: str, session=None) -> list[dict]:
    """Image results whose page title names the same brand and model, Amazon/marketplace images removed."""
    tokens = model_tokens(title)
    if not tokens:
        return []
    http = session or requests.Session()
    query = " ".join(re.split(r",|\s[-–|]\s", title)[0].split()[:8])
    resp = http.get(SEARCH_URL, params={"q": query, "count": 20, "safesearch": "strict"},
                    headers={"Accept": "application/json",
                             "X-Subscription-Token": os.environ["BRAVE_API_KEY"].strip()}, timeout=30)
    resp.raise_for_status()
    out = []
    for r in resp.json().get("results", []):
        img = (r.get("properties") or {}).get("url") or (r.get("thumbnail") or {}).get("src")
        page = r.get("url") or ""
        if not img or any(b in (img + " " + page).lower() for b in BLOCKED):
            continue
        if matches(f"{r.get('title', '')} {page}", tokens):
            out.append({"image": img, "thumb": (r.get("thumbnail") or {}).get("src"), "page": page,
                        "title": r.get("title", "")})
    return out[:MAX_CANDIDATES]


def _fetch(url: str, http) -> "Image.Image":
    from PIL import Image
    resp = http.get(url, headers=UA, timeout=30)
    resp.raise_for_status()
    img = Image.open(io.BytesIO(resp.content)).convert("RGB")
    if min(img.size) < 200:
        raise ValueError("image too small")
    return img


def describe(img, subject: str, http) -> str:
    """Words only: what the product looks like. '' when the photo isn't a clear photo of the product."""
    from . import illustrate
    small = img.copy()
    small.thumbnail((768, 768))
    buf = io.BytesIO()
    small.save(buf, "JPEG", quality=88)
    result = illustrate._run(http, illustrate.VISION_MODEL, {
        "max_tokens": 220,
        "messages": [{"role": "user", "content": [
            {"type": "text", "text": DESCRIBE.format(subject=subject)},
            {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,"
                                                + base64.b64encode(buf.getvalue()).decode()}}]}]})
    text = str(result.get("response") or result.get("description") or "").strip()
    if not text or text.upper().startswith("NONE") or len(text) < 40:
        return ""
    return text


def find_description(title: str, subject: str, session=None, log=print) -> str:
    """Description of the exact product from the first suitable web photo, or ''."""
    if not configured():
        return ""
    http = session or requests.Session()
    try:
        candidates = search(title, http)
    except Exception as exc:
        log(f"  reference search failed: {exc}")
        return ""
    if not candidates:
        log("  no reference photo of this exact model found")
    for c in candidates:
        for url in (c["image"], c.get("thumb")):
            if not url:
                continue
            try:
                text = describe(_fetch(url, http), subject, http)
            except Exception as exc:
                log(f"  reference photo skipped ({exc})")
                continue
            if text:
                log(f"  reference: {c['page'] or url}")
                return text
            break  # the photo itself wasn't suitable; try the next result
    return ""
