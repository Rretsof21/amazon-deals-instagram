"""Short, friendly auto-replies to comments on our own recent posts.

Rules: only our posts from the last 3 days, at most one reply per comment, never to our own
comments, never to comments with links, @mentions-only or spammy text, and a cap per run.
LINK comments are skipped because Meta's Comment to Message already DMs those people.
Replies rotate through varied wording so they never read like copy-paste.
Needs the instagram_manage_comments permission on the Page token.
"""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timedelta

MAX_PER_RUN = 8
QUESTION = re.compile(r"\b(price|cost|how much|where|link|buy|still|available|work|worth|does it|is it|\?)", re.I)
NEGATIVE = re.compile(r"\b(scam|fake|spam|trash|garbage|hate|worst|stupid|ripoff|rip off)\b", re.I)
SPAMMY = re.compile(r"(https?://|www\.|\.com\b|dm me|check my|follow me|promo|collab\?|crypto|forex)", re.I)

QUESTION_REPLIES = [
    "Great question! Full details are on our link page (link in bio), it's deal #{n} 🙌",
    "Thanks for asking! Tap the link in our bio and look for deal #{n} for the current price.",
    "It's deal #{n} on the link in our bio, the price there is always the live one 👍",
    "You'll find it as deal #{n} via the link in bio. Deals can end fast, so check soon!",
]
POSITIVE_REPLIES = [
    "Right?! Glad you like this one 😄",
    "Thanks! This one's a fun find 🙌",
    "Appreciate it! More unique tech finds coming daily ⚡",
    "So glad you like it! Would you use it?",
    "Thanks for the love! 💚",
]


def _pick(options: list[str], comment_id: str) -> str:
    return options[int(hashlib.sha1(comment_id.encode()).hexdigest(), 16) % len(options)]


def choose_reply(text: str, comment_id: str, deal_no, keyword: str = "") -> str | None:
    t = (text or "").strip()
    if not t or SPAMMY.search(t) or NEGATIVE.search(t):
        return None
    if keyword and t.strip(" .!").upper() == keyword.upper():
        return None  # Comment to Message handles it
    if re.fullmatch(r"(@\w+[\s,]*)+", t):
        return None  # just tagging a friend
    if QUESTION.search(t):
        return _pick(QUESTION_REPLIES, comment_id).format(n=deal_no or "?") if deal_no else \
            "Thanks for asking! Everything's on our link page, link in bio 🙌"
    if len(t) <= 120:
        return _pick(POSITIVE_REPLIES, comment_id)
    return None


def run(ig, state: dict, now: datetime, our_username: str = "", keyword: str = "", log=print) -> int:
    replied = state.setdefault("replied_comments", [])
    done = set(replied)
    recent, seen = [], set()
    for p in reversed(state.get("posted", [])):
        if p.get("removed") or p.get("media_id") in seen or datetime.fromisoformat(p["posted_at"]) < now - timedelta(days=3):
            continue
        seen.add(p.get("media_id"))
        recent.append(p)
    sent = 0
    for p in recent:
        try:
            comments = ig._call("GET", f"{p['media_id']}/comments", fields="id,text,username").get("data", [])
        except Exception as exc:
            log(f"Couldn't read comments ({exc}); needs the instagram_manage_comments permission.")
            return sent
        for c in comments:
            if sent >= MAX_PER_RUN:
                break
            if c["id"] in done or (our_username and c.get("username", "").lower() == our_username.lower()):
                continue
            reply = choose_reply(c.get("text", ""), c["id"], p.get("deal_no"), keyword)
            done.add(c["id"])
            replied.append(c["id"])
            if not reply:
                continue
            try:
                ig._call("POST", f"{c['id']}/replies", message=reply)
                sent += 1
            except Exception as exc:
                log(f"Reply failed: {exc}")
    del replied[:-2000]  # keep the list bounded
    if sent:
        log(f"Replied to {sent} comment(s)")
    return sent
