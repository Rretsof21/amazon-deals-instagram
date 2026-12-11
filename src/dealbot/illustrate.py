"""Optional AI illustrations for manual posts via Cloudflare Workers AI (free tier:
10,000 Neurons/day; one 1024px flux-1-schnell image is roughly 60).

Images show a generic version of the product type (taken from the product name),
checked by a vision model; the card footer notes the image is an illustration.
"""
from __future__ import annotations

import base64
import io
import os
import re

import requests

MODEL = "@cf/black-forest-labs/flux-1-schnell"
VISION_MODEL = "@cf/meta/llama-4-scout-17b-16e-instruct"  # llava-1.5 was retired 2026-11-20
RETRY_HINTS = ("", " Studio-style shot, the product fills most of the frame, colours exactly as described.",
               " Simple plain light-gray backdrop, the product alone in sharp focus, true colours and shape.")
SCENES = {
    "home tech": "on a tidy pastel kitchen counter or shelf",
    "gadgets": "on a clean pastel desk setup",
    "home": "on a tidy pastel kitchen counter or shelf",
    "electronics": "on a clean pastel desk setup",
}


class IllustrationError(RuntimeError):
    pass


def configured() -> bool:
    return bool(os.environ.get("CLOUDFLARE_ACCOUNT_ID", "").strip() and
                os.environ.get("CLOUDFLARE_API_TOKEN", "").strip())


KNOWN_BRANDS = {"amazon", "apple", "samsung", "sony", "jbl", "bose", "ninja", "keurig", "dyson", "shark",
                "anker", "instant", "cuisinart", "kitchenaid", "lg", "beats", "google", "echo", "fire", "kindle",
                "ring", "blink", "roku", "philips", "oral-b", "lenovo", "hp", "dell", "logitech", "nespresso"}


# Product types, longest first wins. Used to tell the image model WHAT to draw.
PRODUCT_TYPES = """
over-ear headphones|on-ear headphones|noise cancelling headphones|headphones|headset|earbuds|earphones
bluetooth speaker|portable speaker|smart speaker|speaker|soundbar|subwoofer|smart display|alarm clock
digital picture frame|picture frame|photo frame|e-reader|tablet|laptop|chromebook|monitor|keyboard|mouse
webcam|microphone|charger|charging station|power bank|portable charger|cable|router|mesh wifi|camera
security camera|doorbell|smart plug|smart bulb|light bulbs|streaming stick|streaming device|tv|television
projector|smartwatch|fitness tracker|watch|hard drive|ssd|flash drive|memory card|game controller
controller|gaming headset|printer|electric toothbrush|hair dryer|shaver|trimmer
air fryer|blender|coffee maker|espresso machine|coffee grinder|kettle|toaster oven|toaster|microwave
pressure cooker|multi-cooker|slow cooker|stand mixer|hand mixer|food processor|rice cooker|juicer
waffle maker|ice maker|knife set|cookware set|frying pan|skillet|dutch oven|pots and pans|baking sheet
cutting board|kitchen scale|meat thermometer|food storage containers|water bottle|tumbler|dish rack
robot vacuum|cordless vacuum|vacuum cleaner|vacuum|mop|air purifier|humidifier|dehumidifier
space heater|heater|tower fan|fan|desk lamp|floor lamp|lamp|string lights|mattress topper|mattress
pillow|sheet set|sheets|comforter|blanket|towels|bath towels|rug|curtains|shower head|storage bins
organizer|shelf|bookshelf|desk|office chair|chair|mirror|trash can|wall clock|clock|candle|diffuser
smart bird feeder|bird feeder|levitating lamp|levitating plant pot|mini projector|portable projector|smart ring
bluetooth tracker|item tracker|key finder|label maker|mini printer|instant camera|action camera|dash cam
portable monitor|monitor light bar|light bar|mechanical keyboard|vr headset|drone|electric scooter|e-bike
smart glasses|translator|smart garden|plant monitor|smart lock|video doorbell|robot lawn mower|pool robot
water flosser|massage gun|neck massager|heated jacket|hand warmer|mug warmer|smart mug|led strip lights
""".strip().splitlines()
PRODUCT_TYPES = sorted({t for line in PRODUCT_TYPES for t in line.split("|")}, key=len, reverse=True)
_TYPE_RE = re.compile(r"\b(" + "|".join(re.escape(t) for t in PRODUCT_TYPES) + r")\b", re.I)
# Device names whose titles don't always say what they are.
ALIASES = {"echo show": "smart display with a screen", "echo dot": "small round smart speaker",
           "echo pop": "small smart speaker", "echo spot": "small round smart alarm clock with a screen",
           "kindle": "e-reader", "fire tv": "TV streaming stick", "fire tablet": "tablet", "airpods": "wireless earbuds",
           "ring doorbell": "video doorbell", "roomba": "robot vacuum",
           "jbl clip": "small portable bluetooth speaker with a carabiner clip", "jbl flip": "portable bluetooth speaker",
           "jbl charge": "portable bluetooth speaker", "jbl go": "small portable bluetooth speaker",
           "beats pill": "portable bluetooth speaker", "bose soundlink": "portable bluetooth speaker"}
DESCRIPTORS = {"wireless", "bluetooth", "portable", "waterproof", "smart", "digital", "cordless", "electric",
               "stainless", "steel", "glass", "wooden", "ceramic", "compact", "mini", "large", "rechargeable",
               "noise", "cancelling", "over-ear", "true", "hd", "led", "white", "black", "silver", "gray",
               "grey", "blue", "red", "green", "pink", "graphite", "glacier", "charcoal"}


def product_type(title: str) -> str:
    """What the item IS, in plain words ("wireless over-ear headphones"), or "" if unknown."""
    low = title.lower()
    for key, words in ALIASES.items():
        if key in low:
            return words
    m = _TYPE_RE.search(low)
    if not m:
        return ""
    before = re.findall(r"[a-z-]+", low[:m.start()])[-3:]
    extra = [w for w in before if w in DESCRIPTORS and w not in m.group(1)]
    return " ".join(extra + [m.group(1)])


def generic_subject(title: str) -> str:
    """A brand-free description of the item for the image model."""
    kind = product_type(title)
    if kind:
        return kind
    words = re.sub(r"[,(].*$", "", title).split()  # keep the part before the first comma/bracket
    if len(words) > 2:
        words = words[1:]  # first word of a product title is almost always the brand
    keep = [w for w in words
            if w.lower().strip(".-") not in KNOWN_BRANDS and not re.search(r"\d", w)]
    return " ".join(keep[:8]) or title


# Colour names as Amazon writes them -> plain colours an image model draws reliably.
COLORS = {
    "rose gold": "rose gold", "space gray": "dark space gray", "space grey": "dark space gray",
    "shadow grey": "dark charcoal gray", "shadow gray": "dark charcoal gray", "french gray": "light warm gray",
    "french grey": "light warm gray", "midnight blue": "midnight navy blue", "glacier blue": "pale icy blue",
    "lunar white": "soft white", "sage green": "sage green", "matte black": "matte black", "jet black": "black",
    "graphite": "dark graphite gray", "charcoal": "charcoal gray", "gunmetal": "gunmetal gray", "titanium": "titanium silver",
    "black": "black", "white": "white", "grey": "gray", "gray": "gray", "silver": "silver", "gold": "gold",
    "blue": "blue", "navy": "navy blue", "red": "red", "green": "green", "pink": "pink", "purple": "purple",
    "beige": "beige", "brown": "brown", "orange": "orange", "yellow": "yellow", "teal": "teal", "cream": "cream",
    "slate": "dark slate gray", "obsidian": "black", "onyx": "black", "midnight": "dark midnight blue",
    "porcelain": "off-white", "ivory": "ivory", "sand": "sandy beige", "coral": "coral", "mint": "mint green",
    "lavender": "lavender", "lilac": "lilac", "olive": "olive green", "burgundy": "burgundy", "copper": "copper",
    "clear": "transparent", "transparent": "transparent", "wood": "natural wood", "walnut": "walnut wood",
}
_COLOR_RE = re.compile(r"\b(" + "|".join(sorted(map(re.escape, COLORS), key=len, reverse=True)) + r")\b", re.I)
# What specific products look like (the brand is never drawn, but its shape is).
SHAPES = {
    "fitbit sense": "a rounded-square (squircle) touchscreen face and a slim sport band",
    "fitbit versa": "a rounded-square (squircle) touchscreen face and a slim sport band",
    "fitbit charge": "a slim band with a narrow rectangular screen",
    "fitbit inspire": "a slim band with a small narrow rectangular screen",
    "apple watch": "a rectangular face with rounded corners and a slim band",
    "garmin venu": "a round watch face and a sport band", "garmin forerunner": "a round watch face with buttons",
    "galaxy watch": "a round watch face", "pixel watch": "a domed round watch face",
    "echo spot": "a round dome shape with a half-moon screen on the front",
    "echo dot": "a small fabric-covered sphere", "echo show": "a slanted screen on a fabric-covered base",
    "bose soundlink max": "a wide rectangular boxy body, fabric grille and a rope carry handle",
    "bose soundlink flex": "a flat rounded-rectangle body and a strap loop",
    "jbl clip": "an oval puck body with an integrated carabiner clip", "jbl flip": "a horizontal cylinder body",
    "jbl charge": "a large horizontal cylinder body", "airpods pro": "small white earbuds with short stems and a white case",
    "airpods": "small white earbuds with stems", "kindle": "a slim tablet with a paper-like screen and thin bezels",
}
_SHAPE_WORDS = re.compile(r"\b(square|rectangular|round|circular|oval|slim|compact|mini|foldable|cylindrical|flat)\b", re.I)


def attributes(title: str) -> tuple[str, str]:
    """(colour, shape) read from the title or description, '' when unknown."""
    low = title.lower()
    colors = list(dict.fromkeys(COLORS[m.group(1).lower()] for m in _COLOR_RE.finditer(low)))
    # "Shadow Grey/Graphite" -> both describe one product; keep at most two
    color = " and ".join(colors[:2])
    shape = next((v for k, v in SHAPES.items() if k in low), "")
    if not shape:
        words = list(dict.fromkeys(w.lower() for w in _SHAPE_WORDS.findall(low)))
        shape = f"a {' '.join(words)} shape" if words else ""
    return color, shape


def build_prompt(title: str, category: str) -> str:
    subject = generic_subject(title)
    color, shape = attributes(title)
    scene = SCENES.get(category.lower(), "in a bright, softly lit setting")
    look = " ".join(x for x in (color, subject) if x)
    detail = []
    if color:
        detail.append(f"The product's colour is exactly {color}; keep the product itself {color}, "
                      "do not recolour it to match the background.")
    else:
        detail.append("Give the product a realistic, understated factory colour (black, gray, white or silver), "
                      "not a pastel or novelty colour.")
    if shape:
        detail.append(f"It has {shape}.")
    # Accurate 3D product render: true shape and colour, but still clearly a render, not a photo.
    return (f"A {look}{', with ' + shape if shape else ''}. Accurate, true-to-life 3D product render: "
            f"the {subject} is the main subject, large and centered in the upper half of the frame, "
            f"{scene}, soft studio lighting, gentle shadows, softly blurred neutral background. "
            + " ".join(detail) +
            " Calm empty space below the product. Generic unbranded design. "
            "Absolutely no text, letters, words, logos, labels or brand marks anywhere. No people.")


def build_reference_prompt(title: str, category: str, description: str) -> str:
    """Same look as build_prompt (soft pastel scene, studio light, room below for the card text),
    but the product itself is drawn from a description of a real photo of it."""
    subject = generic_subject(title)
    scene = SCENES.get(category.lower(), "in a bright, softly lit setting")
    return (f"A {subject}. What it looks like: {description} "
            f"Accurate, true-to-life 3D product render: the {subject} is the main subject, large and centered "
            f"in the upper half of the frame, {scene}, soft studio lighting, gentle shadows, softly blurred "
            "neutral background. Keep the product's exact colours, proportions and details as described; "
            "do not recolour it to match the background. Calm empty space below the product. "
            "Absolutely no text, letters, words, logos, labels or brand marks anywhere. No people.")


def check_question(title: str) -> str:
    subject = generic_subject(title)
    color, shape = attributes(title)
    parts = [f"it clearly shows a {subject}"]
    if color:
        parts.append(f"the {subject} itself is mainly {color}")
    if shape:
        parts.append(f"it has {shape}")
    return "Answer yes only if " + ", and ".join(parts) + ". Otherwise answer no. Answer only yes or no."


def _run(http, model: str, payload: dict) -> dict:
    account = os.environ["CLOUDFLARE_ACCOUNT_ID"].strip()
    token = os.environ["CLOUDFLARE_API_TOKEN"].strip()
    resp = http.post(f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/{model}",
                     headers={"Authorization": f"Bearer {token}"}, json=payload, timeout=120)
    try:
        body = resp.json()
    except ValueError:
        raise IllustrationError(f"Cloudflare returned {resp.status_code}: {resp.text[:200]}")
    if resp.status_code != 200 or body.get("success") is False:
        errors = body.get("errors") or [{"message": resp.text[:200]}]
        raise IllustrationError(f"Cloudflare AI error {resp.status_code}: {errors[0].get('message')}")
    return body.get("result") or body


def ask_vision(img, question: str, session=None) -> str:
    small = img.copy()
    small.thumbnail((384, 384))
    buf = io.BytesIO()
    small.save(buf, "JPEG", quality=85)
    data_url = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()
    result = _run(session or requests.Session(), VISION_MODEL, {
        "max_tokens": 5,
        "messages": [{"role": "user", "content": [
            {"type": "text", "text": question},
            {"type": "image_url", "image_url": {"url": data_url}}]}]})
    return str(result.get("description") or result.get("response") or "").strip()


def shows_product(http, img, title: str) -> bool:
    """Ask a vision model whether the picture shows the product in the right colour and shape. Fails open."""
    try:
        answer = ask_vision(img, check_question(title), http)
    except Exception:
        return True
    return not answer.lower().startswith("no")


def _draw(http, prompt: str):
    from PIL import Image
    result = _run(http, MODEL, {"prompt": prompt, "steps": 6})
    b64 = result.get("image")
    if not b64:
        raise IllustrationError("Cloudflare AI response had no image")
    return Image.open(io.BytesIO(base64.b64decode(b64))).convert("RGB")


def generate(title: str, category: str, session: requests.Session | None = None, attempts: int = 3,
             use_reference: bool = True, log=print):
    """Returns a PIL image of the product, or raises IllustrationError.

    When the product type is known, each image is checked by a vision model and redrawn
    (up to `attempts` times) if the product isn't in it.
    """
    from PIL import Image

    http = session or requests.Session()
    subject = generic_subject(title)
    check = bool(product_type(title))
    if use_reference:
        from . import reference
        description = reference.find_description(title, subject, http, log=log)
        if description:
            try:
                for i in range(2):
                    prompt = build_reference_prompt(title, category, description) + RETRY_HINTS[i]
                    img = _draw(http, prompt)
                    if shows_product(http, img, title):
                        log("  picture drawn from reference photo description")
                        return img
                log("  reference picture failed the check, using the title-only method")
            except IllustrationError as exc:
                log(f"  reference picture failed ({exc}), using the title-only method")
    img = None
    for i in range(attempts if check else 1):
        # flux-1-schnell takes no seed, so vary the wording to get a different picture on retries.
        prompt = build_prompt(title, category) + RETRY_HINTS[i % len(RETRY_HINTS)]
        img = _draw(http, prompt)
        if not check or shows_product(http, img, title):
            return img
    raise IllustrationError(f"AI images didn't show the {subject} after {attempts} tries")
