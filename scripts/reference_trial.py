"""One-off trial: reference photo -> text description -> fresh AI picture.

Reads previews/reference.txt (one per line: ASIN | page URL with the product photo).
The reference photo is only shown to the vision model and never saved, committed or posted;
the image model gets the text description alone. Writes previews/trial/<asin>-compare.jpg
(current card on the left, trial card on the right) and prints the description.
"""
import base64
import io
import json
import re
import sys
from pathlib import Path

import requests
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from dealbot import design, illustrate  # noqa: E402

UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131 Safari/537.36"}
DESCRIBE = ("Describe only the physical product in this photo so an artist could draw it without seeing it: "
            "overall shape and proportions, exact colours and finish, materials, screen, buttons, ports, "
            "stand or strap. Do not mention brand names, logos, text, people or the background. "
            "Two or three sentences.")


def reference_image(page: str) -> Image.Image:
    if re.search(r"\.(jpe?g|png|webp)(\?|$)", page, re.I):
        url = page
    else:
        html = requests.get(page, headers=UA, timeout=30).text
        m = (re.search(r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)', html)
             or re.search(r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image', html)
             or re.search(r'<meta[^>]+name=["\']twitter:image["\'][^>]+content=["\']([^"\']+)', html))
        if not m:
            raise RuntimeError("no og:image on page")
        url = m.group(1).replace("&amp;", "&")
    print("  reference image:", url)
    return Image.open(io.BytesIO(requests.get(url, headers=UA, timeout=30).content)).convert("RGB")


def describe(img: Image.Image) -> str:
    small = img.copy()
    small.thumbnail((768, 768))
    buf = io.BytesIO()
    small.save(buf, "JPEG", quality=88)
    result = illustrate._run(requests.Session(), illustrate.VISION_MODEL, {
        "max_tokens": 220,
        "messages": [{"role": "user", "content": [
            {"type": "text", "text": DESCRIBE},
            {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()}}]}]})
    return str(result.get("response") or result.get("description") or "").strip()


def draw(subject: str, description: str) -> Image.Image:
    prompt = (f"A {subject}. {description} Accurate, true-to-life 3D product render, the {subject} large and "
              "centered in the upper half of the frame on a clean desk, soft studio lighting, softly blurred "
              "neutral background, calm empty space below. Keep the exact colours and shape described. "
              "Absolutely no text, letters, logos or brand marks. No people.")
    result = illustrate._run(requests.Session(), illustrate.MODEL, {"prompt": prompt, "steps": 6})
    return Image.open(io.BytesIO(base64.b64decode(result["image"]))).convert("RGB")


def side_by_side(left: Path, right: Image.Image, out: Path) -> None:
    a = Image.open(left).convert("RGB").resize((540, 675))
    b = right.convert("RGB").resize((540, 675))
    canvas = Image.new("RGB", (1100, 735), "white")
    canvas.paste(a, (0, 60))
    canvas.paste(b, (560, 60))
    d = ImageDraw.Draw(canvas)
    font = design.font("Bold", 34)
    d.text((20, 12), "Current", fill="black", font=font)
    d.text((580, 12), "Trial (from reference description)", fill="black", font=font)
    canvas.save(out, "JPEG", quality=90)


state = json.loads(Path("data/state.json").read_text())
deals = {d["asin"]: d for d in state.get("queue", []) + state.get("posted", [])}
out = Path("previews/trial")
out.mkdir(parents=True, exist_ok=True)
for line in Path("previews/reference.txt").read_text().splitlines():
    if not line.strip() or line.startswith("#"):
        continue
    asin, page = [p.strip() for p in line.split("|", 1)]
    deal = dict(deals[asin])
    print(f"#{deal.get('deal_no')} {deal['title']}")
    try:
        desc = describe(reference_image(page))
        print("  description:", desc)
        photo = draw(illustrate.generic_subject(deal["title"]), desc)
        card = design.save(dict(deal, asin=f"{asin}-trial"), out, photo)
        side_by_side(Path("docs/cards") / f"{asin}.jpg", Image.open(card), out / f"{asin}-compare.jpg")
        Path(card).unlink()
        print("  saved", out / f"{asin}-compare.jpg")
    except Exception as exc:
        print("  trial failed:", exc)
