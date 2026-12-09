"""Optional AI illustrations for manual posts via Cloudflare Workers AI (free tier:
10,000 Neurons/day; one 1024px flux-1-schnell image is roughly 60).

Images are generic scenes generated from the product name, labelled
"Illustration" on the graphic, so they are never passed off as the real item.
"""
from __future__ import annotations

import base64
import io
import os

import requests

MODEL = "@cf/black-forest-labs/flux-1-schnell"
SCENES = {
    "home": "on a tidy, bright modern kitchen counter or living room shelf",
    "electronics": "on a clean minimalist desk with soft daylight",
}


class IllustrationError(RuntimeError):
    pass


def configured() -> bool:
    return bool(os.environ.get("CLOUDFLARE_ACCOUNT_ID", "").strip() and
                os.environ.get("CLOUDFLARE_API_TOKEN", "").strip())


def build_prompt(title: str, category: str) -> str:
    scene = SCENES.get(category.lower(), "in a bright, clean home setting")
    return (f"Lifestyle product photo of a generic, unbranded {title}, {scene}. "
            "Soft natural light, shallow depth of field, appealing and realistic. "
            "No text, no words, no logos, no brand names, no packaging, no people.")


def generate(title: str, category: str, session: requests.Session | None = None):
    """Returns a PIL image, or raises IllustrationError."""
    from PIL import Image

    account = os.environ["CLOUDFLARE_ACCOUNT_ID"].strip()
    token = os.environ["CLOUDFLARE_API_TOKEN"].strip()
    http = session or requests.Session()
    resp = http.post(
        f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/{MODEL}",
        headers={"Authorization": f"Bearer {token}"},
        json={"prompt": build_prompt(title, category), "steps": 6},
        timeout=120,
    )
    try:
        body = resp.json()
    except ValueError:
        raise IllustrationError(f"Cloudflare returned {resp.status_code}: {resp.text[:200]}")
    if resp.status_code != 200 or body.get("success") is False:
        errors = body.get("errors") or [{"message": resp.text[:200]}]
        raise IllustrationError(f"Cloudflare AI error {resp.status_code}: {errors[0].get('message')}")
    b64 = (body.get("result") or {}).get("image") or body.get("image")
    if not b64:
        raise IllustrationError("Cloudflare AI response had no image")
    return Image.open(io.BytesIO(base64.b64decode(b64))).convert("RGB")
