"""Weekly results summary: Instagram insights for the last 7 days of posts, by format,
opened as a GitHub issue every Monday. Needs the instagram_manage_insights permission;
posts whose numbers can't be read are listed without them."""
from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

METRICS = ["reach", "saved", "shares", "likes", "comments"]


def media_insights(ig, media_id: str) -> dict:
    for metrics in (METRICS + ["views", "ig_reels_avg_watch_time"], METRICS + ["views"], METRICS,
                    ["reach", "likes", "comments"]):
        try:
            data = ig._call("GET", f"{media_id}/insights", metric=",".join(metrics)).get("data", [])
            return {m["name"]: (m.get("values") or [{}])[0].get("value", m.get("total_value", {}).get("value"))
                    for m in data}
        except Exception as exc:
            last = exc
    return {"error": str(last)[:120]}


def build_report(state: dict, ig, now: datetime, tz: str, stats_out: dict | None = None) -> tuple[str, str]:
    start = now - timedelta(days=7)
    posts, seen = [], set()
    for p in state.get("posted", []):
        if p.get("removed") or datetime.fromisoformat(p["posted_at"]) < start or p.get("media_id") in seen:
            continue
        seen.add(p.get("media_id"))
        posts.append(p)
    local = now.astimezone(ZoneInfo(tz))
    title = f"📊 Weekly results: {(local - timedelta(days=7)).strftime('%b %-d')} to {local.strftime('%b %-d')}"
    if not posts:
        return title, "No posts in the last 7 days."
    rows, by_type, by_hook = [], {}, {}
    for p in posts:
        stats = media_insights(ig, p["media_id"]) if ig else {"error": "no Instagram access"}
        if stats_out is not None and "error" not in stats:
            stats_out[p["media_id"]] = stats
        kind = (p.get("media_type") or "IMAGE").title()
        if "error" not in stats:
            agg = by_type.setdefault(kind, {"n": 0, **{m: 0 for m in METRICS}})
            agg["n"] += 1
            for m in METRICS:
                agg[m] += stats.get(m) or 0
        name = p["title"][:45]
        link = f"[{name}]({p['permalink']})" if p.get("permalink") else name
        cells = [str(stats.get(m, "")) if "error" not in stats else "?" for m in METRICS]
        reach = stats.get("reach") or 0
        watch = stats.get("ig_reels_avg_watch_time")
        signal = (f"{1000 * ((stats.get('shares') or 0) + (stats.get('saved') or 0)) / reach:.0f}" if reach else "")
        cells += [f"{watch / 1000:.1f}s" if watch else "", signal]
        if "error" not in stats and p.get("hook_pattern") and reach:
            hp = by_hook.setdefault(p["hook_pattern"], [])
            if p["media_id"] not in [x[0] for x in hp]:
                hp.append((p["media_id"], float(signal)))
        rows.append(f"| {p.get('deal_no', '')} | {link} | {kind} | {p.get('hook_pattern', '')} | " + " | ".join(cells) + " |")
    out = ["Last 7 days on Instagram, per post. Shares and saves matter most for reaching new people; "
           "for Reels, watch time too. *Signal* = shares + saves per 1,000 reach.", "",
           "| Deal | Post | Format | Hook | Reach | Saves | Shares | Likes | Comments | Avg watch | Signal |",
           "|---|---|---|---|---|---|---|---|---|---|---|", *rows, ""]
    if by_hook:
        out += ["### Hook patterns", "", "| Pattern | Posts | Signal |", "|---|---|---|"]
        for k, v in sorted(by_hook.items(), key=lambda kv: -sum(x[1] for x in kv[1]) / len(kv[1])):
            out.append(f"| {k} | {len(v)} | {sum(x[1] for x in v) / len(v):.0f} |")
        out.append("")
    if by_type:
        out += ["### Average per post, by format", "", "| Format | Posts | Reach | Saves | Shares |", "|---|---|---|---|---|"]
        ranked = sorted(by_type.items(), key=lambda kv: -(kv[1]["reach"] / kv[1]["n"]))
        for kind, a in ranked:
            out.append(f"| {kind} | {a['n']} | {a['reach'] // a['n']} | {a['saved'] / a['n']:.1f} | {a['shares'] / a['n']:.1f} |")
        out += ["", f"**Best format this week: {ranked[0][0]}** (highest average reach)."]
        if len(ranked) > 1:
            out.append(f"Weakest: {ranked[-1][0]}. If it stays last for 2 to 3 weeks, consider dropping that slot "
                       "in `config.yml`.")
    if any("| ? | ? | ? | ? | ? |" in r for r in rows):
        out += ["", "_Some numbers couldn't be read. The Instagram token needs the `instagram_manage_insights` "
                "permission (see SETUP.md)._"]
    out += ["", "Amazon clicks and earnings per channel: Associates Central → Reports → Tracking ID summary.",
            "Close this issue when you've read it."]
    return title, "\n".join(out)
