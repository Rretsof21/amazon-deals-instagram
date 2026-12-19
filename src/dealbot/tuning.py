"""Weekly auto-tuning from Instagram results, stored in state.json under "tuning".

Posting times: each week every slot gets one trial day an hour earlier or later. After at least
2 trials, if the trial hour averages 20%+ more reach than the usual hour, the slot moves there
(at most 2 hours from the config time). Hashtags: the weakest global hashtag (4+ posts, below
average reach) is swapped for an untried one from `hashtag_pool`. Changes are listed in the
weekly results issue; edit config.yml or delete "tuning" from state.json to reset.
"""
from __future__ import annotations

import random
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

LOOKBACK = timedelta(days=28)
MIN_TRIALS = 2
GAIN = 1.2


def _shift(t: str, hours: int) -> str:
    h, m = (int(x) for x in t.split(":"))
    return f"{(h + hours) % 24:02d}:{m:02d}"


def slot_time(cfg, state: dict, slot: str, day) -> str:
    """The time a config slot actually posts on `day` (override and trial aware)."""
    tun = (state or {}).get("tuning") or {}
    for tr in tun.get("trials", []):
        if tr["slot"] == slot and tr["date"] == day.isoformat():
            return tr["time"]
    return tun.get("slots", {}).get(slot, slot)


def hashtags(cfg, state: dict) -> list[str]:
    return ((state or {}).get("tuning") or {}).get("hashtags") or cfg.hashtags


def _reach_by(posts: list[dict], stats: dict, key) -> dict:
    out = {}
    for p in posts:
        r = (stats.get(p.get("media_id")) or {}).get("reach")
        if r is None:
            continue
        for k in key(p):
            out.setdefault(k, []).append(r)
    return out


def tune(cfg, state: dict, stats: dict, now: datetime, rng=None) -> list[str]:
    """`stats`: media_id -> insights dict. Returns human-readable notes of what changed."""
    rng = rng or random.Random(now.date().toordinal())
    tz = ZoneInfo(cfg.timezone)
    tun = state.setdefault("tuning", {})
    tun.setdefault("slots", {})
    notes = []
    posts = [p for p in state.get("posted", []) if datetime.fromisoformat(p["posted_at"]) >= now - LOOKBACK
             and p.get("slot")]
    # --- posting times
    for slot in cfg.post_slots:
        current = tun["slots"].get(slot, slot)
        mine = [p for p in posts if p["slot"] == slot]
        by_time = _reach_by(mine, stats, lambda p: [p.get("slot_time") or slot])
        base = by_time.get(current, [])
        for t, vals in by_time.items():
            if t == current or len(vals) < MIN_TRIALS or not base:
                continue
            far = abs(int(t[:2]) - int(slot[:2])) > 2
            if not far and sum(vals) / len(vals) >= GAIN * sum(base) / len(base):
                tun["slots"][slot] = t
                notes.append(f"Moved the {slot} post to {t}: about "
                             f"{round(100 * (sum(vals) / len(vals)) / (sum(base) / len(base)) - 100)}% more reach.")
                current = t
                break
    # new trials for next week, one day per slot, alternating earlier/later
    tun["trials"] = []
    days = list(range(1, 8))
    rng.shuffle(days)
    for i, slot in enumerate(cfg.post_slots):
        current = tun["slots"].get(slot, slot)
        step = rng.choice([-1, 1])
        t = _shift(current, step)
        if abs(int(t[:2]) - int(slot[:2])) > 2:
            t = _shift(current, -step)
        day = (now.astimezone(tz) + timedelta(days=days[i % 7])).date()
        tun["trials"].append({"slot": slot, "date": day.isoformat(), "time": t})
    # --- hook patterns (growth plan): score = (shares + saves) per reach, 2+ posts each
    per = {}
    for p in posts + [q for q in state.get("posted", []) if not q.get("slot")
                      and datetime.fromisoformat(q["posted_at"]) >= now - LOOKBACK]:
        st = stats.get(p.get("media_id")) or {}
        if p.get("hook_pattern") and st.get("reach"):
            per.setdefault(p["hook_pattern"], {})[p["media_id"]] = ((st.get("shares") or 0) + (st.get("saved") or 0)) / st["reach"]
    scores = {k: round(sum(v.values()) / len(v), 4) for k, v in per.items() if len(v) >= 2}
    if scores:
        tun["hook_scores"] = scores
        best = max(scores, key=scores.get)
        notes.append(f"Best hook pattern so far: {best} ({scores[best] * 1000:.0f} shares + saves per 1,000 reach); "
                     "it will be used more often.")
    # --- hashtags
    active = list(hashtags(cfg, state))
    pool = [h for h in (cfg.hashtag_pool or []) if h not in active and h not in tun.get("tried", [])]
    by_tag = _reach_by(posts, stats, lambda p: [w for w in (p.get("caption") or "").split() if w.startswith("#")])
    all_reach = [(stats.get(p.get("media_id")) or {}).get("reach") for p in posts]
    all_reach = [r for r in all_reach if r is not None]
    if pool and all_reach:
        avg = sum(all_reach) / len(all_reach)
        scored = [(sum(by_tag[h]) / len(by_tag[h]), h) for h in active if len(by_tag.get(h, [])) >= 4]
        if scored:
            worst_avg, worst = min(scored)
            if worst_avg < avg:
                new = pool[0]
                active[active.index(worst)] = new
                tun["hashtags"] = active
                tun.setdefault("tried", []).append(worst)
                notes.append(f"Swapped hashtag {worst} (below-average reach) for {new}.")
    return notes
