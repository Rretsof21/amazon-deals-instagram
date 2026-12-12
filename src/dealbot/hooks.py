"""First-frame hooks from the growth plan: 8 patterns a stranger gets in 2 seconds.

Each deal gets a hook (7 words max) plus up to 3 short benefit beats for the Reel. Text is
written by a small Cloudflare Workers AI model from the product title only (so it can't invent
facts the title doesn't support) and checked: no dollar prices, no first person, no brand or
model names. If the model is unavailable or its text fails a check, a template is used.

Which pattern a post uses: the first posts follow the plan's launch order (simple to bolder);
after that, patterns are picked by their shares + saves per reach from the weekly tuning, with
some exploration so new patterns keep getting tried.
"""
from __future__ import annotations

import json
import random
import re

TEXT_MODEL = "@cf/meta/llama-3.3-70b-instruct-fp8-fast"
MAX_HOOK_WORDS = 7
MAX_BEAT_WORDS = 4

PATTERNS = {
    "novelty": "Wait, that exists: name the product type and its most surprising ability, e.g. 'A desk lamp that floats.'",
    "problem": "Problem first: a short question naming an everyday problem this product solves, e.g. 'Phone always dying in bed?'",
    "replaces": "Replaces 3 things: name up to three everyday items it replaces, e.g. 'Replaces your clock, speaker and night light.'",
    "percent": "Category + % off: the product type and the discount, e.g. 'Noise-canceling headphones, 40% off today.'",
    "gift": "Gift for a person: a specific kind of person it suits, e.g. 'Gift for the dad who has every gadget.'",
    "send": "Send this to: a friend with a specific habit or problem it fixes, e.g. 'Send this to the friend who loses their keys.'",
    "contrast": "Practical contrast: push back on an assumption, e.g. 'You don't need a smart home for this.'",
}
REEL_PATTERNS = ["novelty", "problem", "replaces", "percent", "gift", "send", "contrast"]
CAROUSEL_THEMES = {
    "countdown": "{n} tech finds nobody's talking about. #3 is weird.",
    "gift_person": "Gifts for the person who has every gadget.",
    "under_radar": "Under-the-radar gifts for people who hate gadgets.",
}
# The plan's first 10 posts, split into the daily Reel and the daily carousel.
# ("Tech that cuts a subscription" is left out: it needs an honest savings claim per item.)
LAUNCH_REELS = [("novelty", False), ("novelty", False), ("problem", False), ("gift", False),
                ("replaces", False), ("send", True), ("contrast", True)]
LAUNCH_CAROUSELS = ["countdown", "under_radar", "gift_person"]
EXPLORE = 0.25
BANNED = re.compile(r"\$|\busd\b|\bdollars?\b|\b(i|i'm|i've|my|we|our|we're)\b|link in bio|follow", re.I)


def _words(text: str) -> int:
    return len(text.split())


def product_type(title: str) -> str:
    from .illustrate import generic_subject
    return generic_subject(title)


def _brand_tokens(title: str) -> list[str]:
    from .reference import model_tokens
    toks = model_tokens(title)
    return toks or [w.lower() for w in title.split()[:1] if w[:1].isupper()]


def _clean(text: str) -> str:
    text = " ".join(str(text).replace("\n", " ").split()).strip(" \"'")
    return text[:1].upper() + text[1:] if text else text


def valid(text: str, title: str, max_words: int) -> bool:
    if not text or _words(text) > max_words or BANNED.search(text):
        return False
    low = re.sub(r"[^a-z0-9]+", "", text.lower())
    return not any(t and len(t) > 2 and t in low for t in _brand_tokens(title))


def template(deal: dict, pattern: str) -> str:
    kind = product_type(deal.get("title", "")) or "gadget"
    pct = deal.get("percent_off")
    a = "An" if kind[:1].lower() in "aeiou" else "A"
    if pattern == "percent" and pct:
        return _clean(f"{kind}, {pct}% off today.")
    if pattern == "gift":
        return _clean(f"Gift idea for the gadget lover.")
    if pattern == "send":
        return "Send this to your gadget friend."
    if pattern == "novelty" and not pct:
        return "Wait, this exists?"
    if pct:
        return _clean(f"{kind}, {pct}% off today.")
    return _clean(f"{a} {kind} worth a look.") if _words(f"{a} {kind} worth a look.") <= MAX_HOOK_WORDS else "Wait, this exists?"


def template_beats(title: str) -> list[str]:
    """Feature phrases straight from the title: 'Pixel Screen with DIY Faces' -> ['Pixel screen', 'DIY faces']."""
    parts = re.split(r",|\s[-–|/]\s|\swith\s|\sand\s|\sfor\s|\(|\)", title)[1:]
    out = []
    for p in parts:
        p = " ".join(p.split())
        if p and 1 <= _words(p) <= MAX_BEAT_WORDS and not re.search(r"\$", p):
            out.append(p[:1].upper() + p[1:])
        if len(out) == 3:
            break
    return out


def _ask_model(title: str, pattern: str, pct, http) -> dict:
    from . import illustrate
    rules = (f"Write Instagram Reel on-screen text for this Amazon product: \"{title}\""
             + (f" ({pct}% off today)" if pct else "") + ".\n"
             f"Hook pattern: {PATTERNS[pattern]}\n"
             f"Rules: hook at most {MAX_HOOK_WORDS} words; name the product TYPE, never the brand or model; "
             "no prices or dollar amounts; no first person (I, my, we); no 'link in bio' or 'follow'; "
             "only claims the product title supports. Also write exactly 3 benefit beats of at most "
             f"{MAX_BEAT_WORDS} words each, taken from features in the title.\n"
             'Reply with JSON only: {"hook": "...", "beats": ["...", "...", "..."]}')
    result = illustrate._run(http, TEXT_MODEL, {"messages": [{"role": "user", "content": rules}], "max_tokens": 160})
    raw = result.get("response")
    if isinstance(raw, dict):
        return raw
    m = re.search(r"\{.*\}", str(raw or ""), re.S)
    return json.loads(m.group(0)) if m else {}


def write(deal: dict, pattern: str, session=None) -> dict:
    """{"hook", "beats", "pattern", "source"} for one deal."""
    from . import illustrate
    title = deal.get("title", "")
    hook, beats, source = "", [], "template"
    if illustrate.configured():
        import requests
        try:
            got = _ask_model(title, pattern, deal.get("percent_off"), session or requests.Session())
            h = _clean(got.get("hook", ""))
            if valid(h, title, MAX_HOOK_WORDS):
                hook, source = h, "ai"
            beats = [_clean(b) for b in (got.get("beats") or []) if valid(_clean(b), title, MAX_BEAT_WORDS)][:3]
        except Exception:
            pass
    if not hook:
        hook = template(deal, pattern)
    if len(beats) < 2:
        beats = template_beats(title)
    return {"hook": hook, "beats": beats, "pattern": pattern, "source": source}


def _scores(state: dict) -> dict:
    return ((state or {}).get("tuning") or {}).get("hook_scores") or {}


def next_reel_pattern(state: dict, rng=None) -> tuple[str, bool]:
    """(pattern, trial) for the next Reel. Advances the launch plan."""
    h = state.setdefault("hooks", {"reels": 0, "carousels": 0})
    n = h.get("reels", 0)
    h["reels"] = n + 1
    if n < len(LAUNCH_REELS):
        return LAUNCH_REELS[n]
    return _pick(REEL_PATTERNS, _scores(state), rng), False


def next_carousel_theme(state: dict, rng=None) -> str:
    h = state.setdefault("hooks", {"reels": 0, "carousels": 0})
    n = h.get("carousels", 0)
    h["carousels"] = n + 1
    if n < len(LAUNCH_CAROUSELS):
        return LAUNCH_CAROUSELS[n]
    return _pick(list(CAROUSEL_THEMES), _scores(state), rng)


def _pick(options: list[str], scores: dict, rng=None) -> str:
    rng = rng or random.Random()
    known = {o: scores[o] for o in options if o in scores}
    if not known or rng.random() < EXPLORE:
        untried = [o for o in options if o not in scores]
        return rng.choice(untried or options)
    return max(known, key=known.get)


def carousel_hook(theme: str, n: int) -> str:
    text = CAROUSEL_THEMES.get(theme, CAROUSEL_THEMES["countdown"])
    if theme == "countdown" and n < 3:
        return f"{n} tech finds nobody's talking about."
    return text.format(n=n)


CLOSERS = [
    "Send this to someone who'd use it.",
    "Save this for gift shopping.",
    "Would you use this?",
    "Send this to the friend who needs it.",
]


def closer(deal_no: int | None) -> str:
    return CLOSERS[(deal_no or 0) % len(CLOSERS)]
