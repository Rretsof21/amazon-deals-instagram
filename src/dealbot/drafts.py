"""Ready-to-paste drafts the user posts themselves (posting to Reddit, groups or other people's
DMs is not automated: those places treat automated or affiliate posting as spam)."""
from __future__ import annotations

from .captions import _keyword


def render(deals: list[dict], site_url: str, handle: str, day_label: str) -> str:
    if not deals:
        return ""
    lines = []
    for d in deals[:10]:
        pct = f" ({d['percent_off']}% off right now)" if d.get("percent_off") else ""
        lines.append(f"- #{d.get('deal_no', '')} {_keyword(d)}{pct}")
    picks = "\n".join(lines)
    top = deals[0]
    reddit = (f"**Title:** {len(deals)} unusual tech finds on sale today ({day_label})\n\n"
              f"Found these while digging through Amazon deals today:\n\n{picks}\n\n"
              f"Full list with links: {site_url}\n\n"
              "Disclosure: I run this list and earn a small commission if you buy through it (no extra cost to you).")
    group = (f"Unique tech finds on sale today 👇\n\n{picks}\n\n"
             f"Links for each one (by number): {site_url}\n#ad, I earn from qualifying purchases.")
    collab = (f"Hey! I run @{handle}, a page for unique tech finds on Amazon. I love your content and think our "
              f"audiences overlap. Want to co-post a Collab gift guide? I'll make the graphics (5 finds, e.g. "
              f"the {_keyword(top).lower()}), you add your take, and it shows on both our feeds. No cost, just reach for both of us.")
    return "\n".join([
        "<details><summary><b>Ready-to-paste drafts</b> (post these yourself)</summary>", "",
        "**Reddit** (check each subreddit's rules first: many ban affiliate links, so this links to your page "
        "and discloses. Good fits: subreddits that allow deal or gift posts.)", "", "```", reddit, "```", "",
        "**Facebook group post** (only in groups that allow deals; keep the #ad)", "", "```", group, "```", "",
        "**Collab DM** (send to 1 or 2 small tech, desk-setup or gift accounts a week)", "", "```", collab, "```",
        "", "</details>"])
